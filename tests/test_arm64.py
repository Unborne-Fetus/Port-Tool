"""Architecture tests use original instruction fixtures, never game inputs."""
import json
from pathlib import Path
import shutil
import struct
import subprocess
import tempfile
import unittest

from porttool.arm64 import decoder, emit_function, UnsupportedARM64
from porttool.switch_arm64 import read_nro, recover, build, pack_nro, TEMPLATES
from porttool.formats import probe
from porttool.projects import Workspace
from porttool.operations import perform


def original_arm64_fixture(directory):
    """A symbol-bearing ELF and NRO containing our own two-instruction program."""
    elf = bytearray(0x4600)
    elf[:16] = b'\x7fELF\x02\x01\x01' + bytes(9)
    struct.pack_into('<HHIQQQIHHHHHH', elf, 16, 3, 183, 1, 0, 64, 0x4400, 0, 64, 56, 3, 64, 7, 6)
    for i, flags in enumerate((5, 4, 6)):
        struct.pack_into('<IIQQQQQQ', elf, 64+i*56, 1, flags, 0x1000+i*0x1000, i*0x1000, i*0x1000, 0x1000, 0x1000, 0x1000)
    elf[0x1100:0x1108] = struct.pack('<II', 0x52800540, 0xd65f03c0)  # mov w0,#42; ret
    strings = b'\0main\0'
    elf[0x4200:0x4200+len(strings)] = strings
    struct.pack_into('<IBBHQQ', elf, 0x4240+24, 1, 0x12, 0, 1, 0x100, 8)
    names = b'\0.text\0.rodata\0.data\0.strtab\0.symtab\0.shstrtab\0'
    elf[0x4300:0x4300+len(names)] = names
    sections = [(1,1,6,0,0x1000,0x1000,0,0,4,0), (7,1,2,0x1000,0x2000,0x1000,0,0,4,0),
                (15,1,3,0x2000,0x3000,0x1000,0,0,8,0), (21,3,0,0,0x4200,len(strings),0,0,1,0),
                (29,2,0,0,0x4240,48,4,1,8,24), (37,3,0,0,0x4300,len(names),0,0,1,0)]
    for i, section in enumerate(sections,1):
        struct.pack_into('<IIQQQQIIQQ', elf, 0x4400+i*64, *section)
    path = directory/'original.elf'
    path.write_bytes(elf)
    nro = pack_nro(path, directory/'original.nro')
    return nro, path


class ARM64Tests(unittest.TestCase):
    def compile_run(self, source):
        cc = shutil.which("cc") or shutil.which("clang")
        if not cc:
            self.skipTest("Native C compiler unavailable")
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "cpu.h").write_bytes((TEMPLATES / "cpu.h").read_bytes())
            (root / "test.c").write_text(source, encoding="utf-8")
            exe = root / ("test.exe" if __import__("os").name == "nt" else "test")
            subprocess.run([cc, "-std=c11", "-O2", str(root / "test.c"), "-o", str(exe)], check=True, capture_output=True)
            return subprocess.check_output([str(exe)], text=True)

    def test_flags_against_mathematical_integer_ranges(self):
        vectors = []
        for bits in (32, 64):
            mask = (1 << bits) - 1
            values = (0, 1, (1 << (bits - 1)) - 1, 1 << (bits - 1), mask)
            for a in values:
                for b in values:
                    for subtract in (False, True):
                        raw = a - b if subtract else a + b
                        result = raw & mask
                        signed = lambda v: v - (1 << bits) if v >= 1 << (bits - 1) else v
                        signed_result = signed(a) - signed(b) if subtract else signed(a) + signed(b)
                        v = not -(1 << (bits - 1)) <= signed_result < (1 << (bits - 1))
                        flags = (8 if signed(result) < 0 else 0) | (4 if result == 0 else 0) | (2 if (a >= b if subtract else raw > mask) else 0) | int(v)
                        vectors.append((bits, a, b, subtract, result, flags))
        lines = ['#include "cpu.h"', 'int main(void){A64 c={0};uint64_t v;']
        for bits, a, b, subtract, _, _ in vectors:
            lines.append(f'v=a64_flags_{"sub" if subtract else "add"}(&c,UINT64_C({a}),UINT64_C({b}),{bits});printf("%llu %u\\n",(unsigned long long)v,c.nzcv);')
        lines.append('return 0;}')
        rows = [tuple(map(int, line.split())) for line in self.compile_run("\n".join(lines)).splitlines()]
        self.assertEqual(rows, [(v[-2], v[-1]) for v in vectors])

    def test_generated_code_zero_extension_flags_and_carry(self):
        # adds w0,w1,w2; cset w3,vs; cset w4,mi; adc x5,x1,x2; ret
        words = [0x2b020020, 0x1a9f77e3, 0x1a9f57e4, 0x9a020025, 0xd65f03c0]
        instructions = list(decoder().disasm(struct.pack("<5I", *words), 0))
        self.assertEqual([i.mnemonic for i in instructions], ["adds", "cset", "cset", "adc", "ret"])
        code, calls, indirect, counts = emit_function("compiled", instructions)
        source = '#include "cpu.h"\n' + code + '\nint main(void){A64 c={0};c.x[1]=0x7fffffff;c.x[2]=1;c.x[30]=123;compiled(&c);printf("%llu %llu %llu %llu %u %llu",(unsigned long long)c.x[0],(unsigned long long)c.x[3],(unsigned long long)c.x[4],(unsigned long long)c.x[5],c.nzcv,(unsigned long long)c.pc);}'
        self.assertEqual(self.compile_run(source), "2147483648 1 1 2147483648 9 123")
        self.assertFalse(calls)
        self.assertFalse(indirect)

    def test_unsupported_simd_stops_recovery(self):
        instructions = list(decoder().disasm(struct.pack("<I", 0x1e622820), 0))
        with self.assertRaises(UnsupportedARM64):
            emit_function("unsupported", instructions)

    def test_nro_bounds_and_architecture_selection(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "input.nro"
            data = bytearray(0x3000)
            struct.pack_into("<4sIII", data, 0x10, b"NRO0", 0, len(data), 0)
            for i in range(3):
                struct.pack_into("<II", data, 0x20 + 8 * i, 0x1000 * i, 0x1000)
            path.write_bytes(data)
            self.assertEqual(probe(path).architecture, "aarch64")
            self.assertEqual(probe(path).format, "switch-nro")
            struct.pack_into("<I", data, 0x30, 0x9000)
            path.write_bytes(data)
            with self.assertRaisesRegex(ValueError, "segments"):
                read_nro(path)

    def test_verified_elf_recovery_compiles_without_claiming_gameplay(self):
        cc = shutil.which("cc") or shutil.which("clang")
        if not cc:
            self.skipTest("Native C compiler unavailable")
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            nro, elf = original_arm64_fixture(root)
            result = recover(nro, elf, root/'port')
            self.assertEqual(result['status'], 'recovered')
            self.assertFalse(result['gameplay_tested'])
            compiled = build(root/'port', 'headless', cc)
            self.assertFalse(compiled['launched'])
            run = subprocess.run([compiled['output'], '--frames', '3', '--data-dir', str(root/'saves')], capture_output=True, text=True, check=True)
            self.assertEqual(json.loads(run.stdout)['frames'], 0)
            project = Workspace(root/'work').create(nro)
            project.configure({'symbols_file':str(elf)})
            recovery = perform(project,'recover')
            self.assertEqual(recovery['backend'], 'arm64-static-c')
            self.assertFalse(recovery['playable'])
            self.assertEqual(perform(project,'audit')['fallback_sites'], 0)
            self.assertEqual(next(b['status'] for b in project.report()['blockers'] if b['id']=='function-map'), 'resolved')
            self.assertEqual(next(b['status'] for b in project.report()['blockers'] if b['id']=='gameplay-validation'), 'open')
            data = bytearray(nro.read_bytes());data[0x100] ^= 1;nro.write_bytes(data)
            with self.assertRaisesRegex(ValueError,'do not match'):
                recover(nro,elf)


if __name__ == "__main__":
    unittest.main()

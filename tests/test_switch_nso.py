"""Synthetic standalone files generated from original ARM64 instructions."""
import hashlib
import json
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest

from lz4 import block

from porttool.analysis import analyze
from porttool.formats import FormatError, probe
from porttool.operations import perform
from porttool.projects import Workspace
from porttool.switch_arm64 import ELF, recover
from test_arm64 import original_arm64_fixture


def pack_fixture(path, elf_path, flags=0, transform=None):
    """Write raw or standard LZ4-block hashed NSO0 from independently authored ELF bytes."""
    elf = ELF(elf_path)
    blob = bytearray(0x100)
    struct.pack_into("<4sIII", blob, 0, b"NSO0", 0, 0, 0x38 | flags)
    for i, load in enumerate(elf.segments):
        raw = load["data"]
        blob.extend(bytes(16))  # File offsets deliberately differ from mapped addresses.
        struct.pack_into("<III", blob, 0x10 + i * 16, len(blob), load["address"], len(raw))
        if flags and i < 2:  # Standard Switchbrew alignment markers.
            struct.pack_into("<I", blob, 0x1c + i * 16, 1)
        payload = block.compress(transform(i, raw) if transform else raw, store_size=False) if flags & (1 << i) else raw
        struct.pack_into("<I", blob, 0x60 + 4 * i, len(payload))
        blob[0xa0 + i * 32:0xc0 + i * 32] = hashlib.sha256(raw).digest()
        blob.extend(payload)
    struct.pack_into("<I", blob, 0x3c, elf.segments[2]["size"] - len(elf.segments[2]["data"]))
    path.write_bytes(blob)
    return blob


def graphics_fixture(root, flags=0, romfs=False):
    """Draw green at rest and red on input; write Framebuffer/PadState to BSS."""
    _, path = original_arm64_fixture(root)
    elf = bytearray(path.read_bytes())
    struct.pack_into("<Q", elf, 64 + 2 * 56 + 40, 0x1100)  # writable PT_LOAD memory size
    hooks = ("framebufferCreate", "framebufferMakeLinear", "appletMainLoop",
             "padUpdate", "framebufferBegin", "framebufferEnd")
    if romfs:hooks+=('romfsInit','fopen','fread','fclose')
    targets = {name: 0x300 + i * 4 for i, name in enumerate(hooks)}
    code = []
    def word(value):
        code.append(value)
    def pc():
        return 0x100 + len(code) * 4
    def bl(name):
        word(0x94000000 | (((targets[name] - pc()) // 4) & 0x3ffffff))
    def adr(r, addr):
        delta = addr - pc()
        word(0x10000000 | ((delta & 3) << 29) | (((delta >> 2) & 0x7ffff) << 5) | r)
    def mov(r, val):
        word(0xd2800000 | (val << 5) | r)

    word(0xaa1e03f4)  # mov x20, x30 (save LR)
    if romfs:
        bl('romfsInit');adr(0,0x1100);adr(1,0x1140);bl('fopen')
        word(0xaa0003f6) # mov x22, x0
        adr(0,0x30c0);mov(1,1);mov(2,4);word(0xaa1603e3);bl('fread')
        word(0xaa1603e0);bl('fclose')
        elf[0x2100:0x2100+len(b'romfs:/pixels/colour.bin\0')]=b'romfs:/pixels/colour.bin\0'
        elf[0x2140:0x2143]=b'rb\0'
    adr(19, 0x3000)  # framebuffer state at BSS start
    adr(21, 0x3080)  # pad state in BSS
    word(0xaa1303e0)  # mov x0, x19
    for i, n in enumerate((0, 1, 1, 1), 1):
        mov(i, n)  # unused nwindow, width, height, RGBA8888
    bl("framebufferCreate")
    bl("framebufferMakeLinear")
    top = pc()
    bl("appletMainLoop")
    end_branch = len(code)
    word(0)  # patched cbz x0, exit
    word(0xaa1503e0)  # mov x0, x21
    bl("padUpdate")
    word(0xaa1303e0)
    mov(1, 0)
    bl("framebufferBegin")
    word(0xf9400aa3)  # ldr x3, [x21, #16]
    word(0xb5000003|((4 if romfs else 3)<<5))  # cbnz x3, red
    if romfs:adr(1,0x30c0);word(0xb9400021) # ldr w1, [x1] from recovered guest fread
    else:mov(1, 0xff00)  # green
    word(0x14000002) # b write
    mov(1, 0xff)    # red
    word(0xb9000001)  # str w1, [x0]
    bl("framebufferEnd")
    word(0x14000000 | (((top - pc()) // 4) & 0x3ffffff))
    code[end_branch] = 0xb4000000 | ((len(code) - end_branch) << 5)
    mov(0, 0)
    word(0xaa1403fe)  # mov x30, x20
    word(0xd65f03c0)  # ret

    struct.pack_into("<" + "I" * len(code), elf, 0x1100, *code)
    strings = b"\0"
    symbols=0x4800 if romfs else 0x4240
    if romfs:elf.extend(bytes(0x5000-len(elf)))
    for index, (name, addr, size) in enumerate(
            [("main", 0x100, len(code) * 4)] + [(name, addr, 4) for name, addr in targets.items()], 1):
        struct.pack_into("<IBBHQQ", elf, symbols + index * 24, len(strings), 0x12, 0, 1, addr, size)
        if name != "main":
            struct.pack_into("<I", elf, 0x1000 + addr, 0xd65f03c0)
        strings += name.encode() + b"\0"
    # Place expanded string and symbol tables at independent offsets.
    elf[0x4000:0x4000 + len(strings)] = strings
    struct.pack_into("<QQ", elf, 0x4400 + 4 * 64 + 24, 0x4000, len(strings))
    struct.pack_into("<Q", elf, 0x4400 + 5 * 64 + 32, (len(hooks) + 2) * 24)
    struct.pack_into('<Q',elf,0x4400+5*64+24,symbols)
    path.write_bytes(elf)
    module = root / "fixture.nso"
    pack_fixture(module, path, flags)
    return module, path


class SwitchNSOTests(unittest.TestCase):
    def test_cli_compile_raw_native_and_render_input(self):
        self._verify_cli_render(flags=0)

    def test_cli_compile_compressed_native_and_render_input(self):
        self._verify_cli_render(flags=7)

    def _verify_cli_render(self, flags):
        cc = shutil.which("cc") or shutil.which("clang")
        if not cc:
            self.skipTest("Native C compiler unavailable")
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            nso, elf = graphics_fixture(root, flags)

            def invoke(*args):
                return json.loads(subprocess.check_output([sys.executable, "-m", "porttool", *map(str, args)],
                                                          text=True, timeout=40))

            metadata = probe(nso)
            self.assertEqual(metadata.format, "switch-nso")
            self.assertEqual(metadata.segments[2].memory_size, 0x1100)
            if flags:
                self.assertLess(metadata.segments[0].size, metadata.segments[0].memory_size)
                analysis = analyze(nso)["analysis"]
                self.assertEqual(analysis["bytes_sampled"], 0)
                self.assertIn("were not disassembled", analysis["warning"])
            self.assertNotEqual(metadata.segments[1].address, metadata.segments[1].offset)
            self.assertEqual(invoke("inspect-switch", nso, "--symbols", elf)["status"], "recovered")
            out = root / "port"
            recovered = invoke("recompile-switch", nso, "--symbols", elf, "--output", out)
            self.assertEqual(recovered["input_format"], "switch-nso")
            self.assertFalse(recovered["cpu_interpreter"])
            self.assertFalse(recovered["gameplay_tested"])
            built = invoke("build-switch", out, "--target", "headless", "--compiler", cc)
            trace = root / "trace.jsonl"
            inputs = root / "input.txt"
            inputs.write_text("2 1\n", encoding="ascii")
            run = subprocess.run([built["output"], "--frames", "4", "--trace", str(trace),
                                  "--input", str(inputs), "--data-dir", str(root / "saves")],
                                 check=True, capture_output=True, text=True, timeout=10)
            self.assertEqual(json.loads(run.stdout)["frames"], 4)
            frames = [json.loads(line) for line in trace.read_text().splitlines()]
            self.assertTrue(any(f["green"] == 1 and f["buttons"] == 0 for f in frames))
            self.assertTrue(any(f["red"] == 1 and f["buttons"] == 1 for f in frames))
            project = Workspace(root / "work").create(nso)
            project.configure({"symbols_file": str(elf)})
            self.assertFalse(perform(project, "recover")["playable"])

    def test_refuses_bad_flags_overlap_data_bss_hash_and_trailer(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _, elf = original_arm64_fixture(root)
            nso = root / "fixture.nso"
            valid = pack_fixture(nso, elf)
            cases = ((4, 1, "version"), (12, 0x78, "Unknown"), (0x6c, 8, "reserved"),
                     (0x20, 0x110, "overlapping"), (0x24, 0, "overlapping"),
                     (0x64, 32, "overlapping"), (0x3c, 0x40000000, "BSS"),
                     (0xc0, 0, "SHA-256"))
            for offset, value, error in cases:
                with self.subTest(error=error, offset=offset):
                    bad = bytearray(valid)
                    struct.pack_into("<I", bad, offset, value)
                    nso.write_bytes(bad)
                    with self.assertRaisesRegex(FormatError, error):
                        probe(nso)
            for bad in (valid + b"x", valid[:-1]):
                nso.write_bytes(bad)
                with self.assertRaises(FormatError):
                    probe(nso)

    def test_mismatch_and_non_text_entry_are_not_emitted(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _, elf = original_arm64_fixture(root)
            nso = root / "fixture.nso"
            pack_fixture(nso, elf)
            initial = elf.read_bytes()
            changed = bytearray(initial)
            changed[0x1100] ^= 1
            elf.write_bytes(changed)
            with self.assertRaisesRegex(ValueError, "do not match NSO0 text"):
                recover(nso, elf, root / "out")
            changed = bytearray(initial)
            struct.pack_into("<Q", changed, 0x4240 + 24 + 8, 0x1000)
            elf.write_bytes(changed)
            self.assertEqual(recover(nso, elf)["status"], "blocked")
            with self.assertRaisesRegex(ValueError, "outside executable"):
                recover(nso, elf, root / "out")
            self.assertFalse((root / "out").exists())

    def test_refuses_dynamic_linking_interpreter_and_tls(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _, elf = original_arm64_fixture(root)
            nso = root / "fixture.nso"
            pack_fixture(nso, elf)
            initial = elf.read_bytes()
            for p_type, reason in ((2, "dynamic linking"), (3, "interpreter"), (7, "thread-local")):
                changed = bytearray(initial)
                struct.pack_into("<H", changed, 56, 4)  # e_phnum
                struct.pack_into("<IIQQQQQQ", changed, 64 + 3 * 56, p_type, 4,
                                 0x4100, 0, 0, 32, 32, 8)
                struct.pack_into("<qQ", changed, 0x4100, 1, 12)  # DT_NEEDED
                elf.write_bytes(changed)
                with self.subTest(p_type=p_type), self.assertRaisesRegex(ValueError, reason):
                    recover(nso, elf, root / "out")
                self.assertFalse((root / "out").exists())

    def test_valid_unused_tls_template_is_retained_but_thread_pointer_access_stops(self):
        with tempfile.TemporaryDirectory() as temporary:
            root=Path(temporary);_,elf=original_arm64_fixture(root);data=bytearray(elf.read_bytes())
            struct.pack_into('<H',data,56,4)
            struct.pack_into('<IIQQQQQQ',data,64+3*56,7,4,0x3100,0x2100,0x2100,16,32,8)
            elf.write_bytes(data);module=root/'module.nso';pack_fixture(module,elf)
            report=recover(module,elf)
            self.assertEqual(report['status'],'recovered');self.assertTrue(report['tls_metadata_present']);self.assertFalse(report['tls_access_supported'])
            struct.pack_into('<I',data,0x1100,0xd53bd040) # MRS x0, TPIDR_EL0
            elf.write_bytes(data);pack_fixture(module,elf)
            report=recover(module,elf)
            self.assertEqual(report['status'],'blocked')
            self.assertTrue(any('mrs' in error for error in report['unresolved']))

    def test_mixed_segments_match_elf_and_reject_bad_lz4(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _, elf = original_arm64_fixture(root)
            nso = root / "fixture.nso"
            valid = pack_fixture(nso, elf, flags=5)
            fmt = probe(nso)
            self.assertEqual([s.confidence for s in fmt.segments], ["lz4-block", "container", "lz4-block"])
            self.assertEqual(recover(nso, elf)["status"], "recovered")
            off, = struct.unpack_from("<I", valid, 0x10)
            stored, = struct.unpack_from("<I", valid, 0x60)
            bad = bytearray(valid)
            bad[off:off + stored] = bytes(stored)
            nso.write_bytes(bad)
            with self.assertRaisesRegex(FormatError, "text LZ4 block"):
                probe(nso)
            pack_fixture(nso, elf, flags=7, transform=lambda i, raw: raw[:-1] if i == 0 else raw)
            with self.assertRaisesRegex(FormatError, "expanded length"):
                probe(nso)
            pack_fixture(nso, elf, flags=7, transform=lambda i, raw: b"Y" + raw[1:] if i == 0 else raw)
            with self.assertRaisesRegex(FormatError, "SHA-256 mismatch"):
                probe(nso)
            # Advertised digest is optional in NSO; matching ELF remains mandatory.
            data = bytearray(nso.read_bytes())
            struct.pack_into("<I", data, 0xc, 0x37)
            nso.write_bytes(data)
            with self.assertRaisesRegex(ValueError, "do not match NSO0 text"):
                recover(nso, elf, root / "output")
            self.assertFalse((root / "output").exists())

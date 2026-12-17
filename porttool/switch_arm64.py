"""Local NRO/NSO/ELF verification and ahead-of-time ARM64 recovery.

This backend deliberately requires matching symbols. It does not decrypt Switch
packages, execute instructions while translating, or ship a CPU interpreter.
The host ABI is a small, explicit libnx subset, not Horizon or NVN emulation.
"""
from __future__ import annotations

from collections import Counter
import hashlib
import json
import os
import platform
from pathlib import Path
import shutil
import struct
import subprocess
import tempfile
import sys
from capstone import arm64 as A

from .arm64 import decoder, emit_function, UnsupportedARM64
from .switch_nso import read_nso, matched_load_image

LIMIT = 256 * 1024 * 1024
BASE = 0x10000000
MEMORY = 64 * 1024 * 1024
TEMPLATES = Path(__file__).with_name("templates") / "switch_arm64"
SDK_INITIALIZERS = {"frame_dummy", "__do_global_dtors_aux",
                    "_GLOBAL__sub_I_eh_globals.cc", "_GLOBAL__sub_I_eh_alloc.cc",
                    "_GLOBAL__sub_D_eh_alloc.cc", "_GLOBAL__sub_D_eh_globals.cc"}

# Symbol boundaries are SDK ABI entries. No title names or fixed game addresses.
HOOKS = {
    "appletMainLoop", "nwindowGetDefault", "framebufferCreate",
    "framebufferMakeLinear", "framebufferBegin", "framebufferEnd", "framebufferClose",
    "padConfigureInput", "padInitializeWithMask", "padUpdate", "svcSleepThread",
    "malloc", "calloc", "realloc", "free", "memcpy", "memmove", "memset", "memcmp",
    "strlen", "strcmp", "strncmp", "strcpy", "strncpy", "strcat", "strchr", "strrchr",
    "rand", "srand", "snprintf", "sprintf", "puts", "printf", "abort", "exit",
    "fopen", "fclose", "fread", "fwrite", "fseek", "ftell", "fflush", "remove", "rename", "mkdir",
    "audoutInitialize", "audoutExit", "audoutStartAudioOut", "audoutStopAudioOut",
    "audoutGetSampleRate", "audoutGetChannelCount", "audoutAppendAudioOutBuffer",
    "audoutGetReleasedAudioOutBuffer", "audoutWaitPlayFinish",
    "romfsInit", "romfsExit",
    "time", "stat", "__cxa_atexit", "atexit", "__cxa_guard_acquire", "__cxa_guard_release", "__cxa_guard_abort",
    "_Znwm", "_Znam", "_ZdlPv", "_ZdaPv", "_ZdlPvm", "_ZdaPvm",
    "__assert_func", "__stack_chk_fail", "__cxa_pure_virtual", "__cxa_throw", "_ZSt9terminatev",
    "_ZSt17__throw_bad_allocv", "_ZSt20__throw_length_errorPKc", "_ZSt19__throw_logic_errorPKc",
    "_ZSt20__throw_out_of_rangePKc", "_ZSt24__throw_out_of_range_fmtPKcz", "_ZSt28__throw_bad_array_new_lengthv",
}


def _read(path):
    path = Path(path)
    if not 0 < path.stat().st_size <= LIMIT:
        raise ValueError("Switch input must be between 1 byte and 256 MiB")
    return path.read_bytes()


def _slice(data, offset, size):
    if offset < 0 or size < 0 or offset + size > len(data):
        raise ValueError(f"Input range outside file: {offset:#x}+{size:#x}")
    return data[offset:offset + size]


def read_nro(path):
    return _read_nro(_read(path))


def _read_nro(data):
    if len(data) < 0x80 or data[0x10:0x14] != b"NRO0":
        raise ValueError("Expected a Switch NRO0 homebrew executable")
    version, size, flags = struct.unpack_from("<III", data, 0x14)
    if version != 0 or size > len(data) or size < 0x80:
        raise ValueError("Invalid NRO version or declared size")
    segments = []
    end = 0
    for index, name in enumerate(("text", "rodata", "data")):
        off, length = struct.unpack_from("<II", data, 0x20 + index * 8)
        if off != end or length % 0x1000 or off + length > size:
            raise ValueError("NRO segments must be contiguous, bounded and page aligned")
        segments.append(dict(name=name, offset=off, address=off, size=length))
        end = off + length
    bss = struct.unpack_from("<I", data, 0x38)[0]
    if end != size or size + bss > MEMORY // 2:
        raise ValueError("NRO exceeds the supported image memory budget")
    # ASET remains local. Do not silently pretend that filesystem support exists.
    asset_tail = len(data) - size
    return dict(data=data, size=size, bss=bss, segments=segments, asset_tail=asset_tail,
                sha256=hashlib.sha256(data).hexdigest())


def pack_nro(elf_path, output):
    """Package an already linked libnx ELF (no assets) for local development.

    This is the standard NRO0 layout, not a host-source shortcut. The same ARM64
    image is what recovery verifies and translates. Production inputs may use
    the SDK's elf2nro instead.
    """
    elf = ELF(elf_path)
    segments = sorted(elf.segments, key=lambda s: s["address"])
    if len(segments) != 3 or [s["flags"] for s in segments] != [5, 4, 6] or segments[0]["address"] != 0:
        raise ValueError("NRO packing requires the standard three-segment libnx ELF")
    starts = [s["address"] for s in segments]
    end = (starts[2] + len(segments[2]["data"]) + 4095) & ~4095
    mem_end = (starts[2] + segments[2]["size"] + 4095) & ~4095
    if end > LIMIT or any(v % 4096 for v in starts):
        raise ValueError("Invalid NRO segment alignment")
    image = bytearray(end)
    for index, s in enumerate(segments):
        stop = starts[index + 1] if index < 2 else end
        if starts[index] + len(s["data"]) > stop:
            raise ValueError("Overlapping NRO segments")
        image[starts[index]:starts[index] + len(s["data"])] = s["data"]
    # Preserve the crt0 branch, MOD0 pointer and HOMEBREW marker at 0..0x10.
    image[0x10:0x80] = bytes(0x70)
    struct.pack_into("<4sIII", image, 0x10, b"NRO0", 0, end, 0)
    for index in range(3):
        stop = starts[index + 1] if index < 2 else end
        struct.pack_into("<II", image, 0x20 + index * 8, starts[index], stop - starts[index])
    struct.pack_into("<I", image, 0x38, mem_end - end)
    Path(output).write_bytes(image)
    read_nro(output)
    return Path(output)


class ELF:
    def __init__(self, path):
        self.data = data = _read(path)
        if data[:6] != b"\x7fELF\x02\x01" or len(data) < 64:
            raise ValueError("Symbols must be a little-endian ELF64")
        h = struct.unpack_from("<HHIQQQIHHHHHH", data, 16)
        if h[1] != 183 or h[0] not in (2, 3) or h[8] != 56 or h[10] != 64:
            raise ValueError("Expected an AArch64 executable/shared ELF with standard tables")
        if h[9] > 128 or not 0 < h[11] <= 16384 or h[12] >= h[11]:
            raise ValueError("ELF table limits exceeded")
        self.segments = []
        self.dynamic = []
        self.interpreter = False
        self.tls = False
        self.tls_segments=[]
        for i in range(h[9]):
            p = struct.unpack("<IIQQQQQQ", _slice(data, h[4] + i * h[8], 56))
            if p[0] == 2:  # PT_DYNAMIC
                self.dynamic.append(_slice(data, p[2], p[5]))
            elif p[0] == 3:  # PT_INTERP
                self.interpreter = True
            elif p[0] == 7:  # PT_TLS
                self.tls = True
                self.tls_segments.append(p)
            elif p[0] == 1:
                if p[5] > p[6] or p[3] + p[6] > MEMORY // 2:
                    raise ValueError("ELF load segment exceeds memory budget")
                self.segments.append(dict(address=p[3], data=_slice(data, p[2], p[5]), size=p[6], flags=p[1]))
        self.sections = [struct.unpack("<IIQQQQIIQQ", _slice(data, h[5] + i * 64, 64)) for i in range(h[11])]
        names = self.section_bytes(self.sections[h[12]])
        self.by_name = {self.string(names, s[0]): s for s in self.sections}
        self.symbols = {}
        self.all_symbols = {}
        for s in self.sections:
            if s[1] not in (2, 11):
                continue
            if s[9] != 24 or s[5] % 24 or s[6] >= len(self.sections) or s[5] // 24 > 200000:
                raise ValueError("Invalid ELF symbol table")
            strings = self.section_bytes(self.sections[s[6]])
            for pos in range(s[4], s[4] + s[5], 24):
                name, info, other, section, address, size = struct.unpack("<IBBHQQ", _slice(data, pos, 24))
                label = self.string(strings, name)
                if section and label:
                    self.all_symbols[label] = address
                    if info & 15 == 2 and size:
                        entry = dict(name=label, address=address, size=size)
                        self.symbols.setdefault(address, entry)
                        if label in HOOKS:
                            self.symbols[address] = entry
        if not any(f["name"] == "main" for f in self.symbols.values()):
            raise ValueError("Matching ELF must contain a sized main function symbol")

    def require_standalone(self):
        if self.interpreter:
            raise ValueError("NSO0 ELF cannot require an interpreter")
        # A template can be present in a standalone SDK image without any
        # recovered function accessing TLS. Keep its exact image bytes. The
        # instruction lowerer still rejects thread-pointer access and threads.
        for p in self.tls_segments:
            if (p[5]>p[6] or p[2]+p[5]>len(self.data) or p[7] and p[7]&(p[7]-1)
                    or p[3]+p[6]>MEMORY//2):
                raise ValueError('Invalid NSO0 ELF thread-local template')
            if p[6] and not any(s['flags']&2 and s['address']<=p[3]<=p[3]+p[6]<=s['address']+s['size']
                                 and self.at(p[3],p[5])==self.data[p[2]:p[2]+p[5]] for s in self.segments):
                raise ValueError('NSO0 ELF thread-local template does not match writable image bytes')
        # The NSO slice has no dynamic loader. Static, local relocation tables
        # in the ELF may still be reviewed by the existing recovery stage.
        for table in self.dynamic:
            if not table or len(table) % 16:
                raise ValueError("Invalid NSO0 ELF dynamic table")
            terminated=False
            for tag,value in struct.iter_unpack('<qQ',table):
                if terminated:
                    if tag or value:raise ValueError('Invalid NSO0 ELF dynamic table after terminator')
                    continue
                if tag==0:terminated=True
                elif tag==1:raise ValueError('NSO0 ELF dynamic linking dependencies are unsupported')
            if not terminated:raise ValueError('Unterminated NSO0 ELF dynamic linking table')

    @staticmethod
    def string(table, offset):
        if offset >= len(table):
            raise ValueError("ELF string index outside table")
        return table[offset:].split(b"\0", 1)[0].decode("utf-8", "replace")

    def section_bytes(self, section):
        return b"" if section[1] == 8 else _slice(self.data, section[4], section[5])

    def at(self, address, size):
        for s in self.segments:
            if s["address"] <= address and address + size <= s["address"] + len(s["data"]):
                return s["data"][address - s["address"]:address - s["address"] + size]
        raise ValueError(f"No ELF file bytes at {address:#x}+{size:#x}")

    def relocations(self):
        result = []
        for s in self.sections:
            if not s[2] & 2:
                continue
            if s[1] == 4:  # SHT_RELA
                if s[9] != 24 or s[5] % 24:
                    raise ValueError("Invalid RELA table")
                for pos in range(s[4], s[4] + s[5], 24):
                    addr, info, addend = struct.unpack("<QQq", _slice(self.data, pos, 24))
                    if info != 1027:  # R_AARCH64_RELATIVE, no unresolved symbols
                        raise ValueError(f"Unsupported dynamic ELF relocation {info & 0xffffffff} at {addr:#x}")
                    result.append((addr, addend))
            elif s[1] == 19:  # SHT_RELR
                if s[5] % 8:
                    raise ValueError("Invalid RELR table")
                cursor = None
                for (value,) in struct.iter_unpack("<Q", self.section_bytes(s)):
                    if value & 1:
                        if cursor is None:
                            raise ValueError("RELR bitmap without base")
                        offsets = [cursor + bit * 8 for bit in range(63) if value & (2 << bit)]
                        cursor += 63 * 8
                    else:
                        offsets = [value]
                        cursor = value + 8
                    for addr in offsets:
                        result.append((addr, struct.unpack("<Q", self.at(addr, 8))[0]))
        if len({a for a, _ in result}) != len(result):
            raise ValueError("Overlapping dynamic relocations")
        return result


def callback_roots(instructions, elf, relocations):
    """Prove constant callback addresses at standard C/C++ ABI boundaries.

    This is bounded static address propagation, not execution. Unknown register
    values stay unknown. It does not guess game addresses from a title database.
    """
    registers = {}
    result = []
    for i in instructions:
        o=i.operands;m=i.mnemonic;value=None;destination=None
        def reg(op):return registers.get(i.reg_name(op.reg)) if op.type==A.ARM64_OP_REG else None
        if m in ("adr", "adrp"):
            destination=i.reg_name(o[0].reg);value=o[1].imm
        elif m in ("add","sub") and len(o)==3 and o[2].type==A.ARM64_OP_IMM:
            destination=i.reg_name(o[0].reg);base=reg(o[1])
            if base is not None:value=base+(o[2].imm<<o[2].shift.value)*(1 if m=="add" else -1)
        elif m=="mov" and o[0].type==A.ARM64_OP_REG:
            destination=i.reg_name(o[0].reg);value=reg(o[1]) if o[1].type==A.ARM64_OP_REG else (o[1].imm if o[1].type==A.ARM64_OP_IMM else None)
        elif m=="ldr" and o[0].type==A.ARM64_OP_REG:
            destination=i.reg_name(o[0].reg);address=None
            if o[1].type==A.ARM64_OP_IMM:address=o[1].imm
            elif o[1].type==A.ARM64_OP_MEM and not o[1].mem.index:
                base=registers.get(i.reg_name(o[1].mem.base))
                if base is not None:address=base+o[1].mem.disp
            if address is not None:
                try:value=relocations.get(address,struct.unpack("<Q",elf.at(address,8))[0])
                except ValueError:pass
        if m=="bl":
            target=elf.symbols.get(o[0].imm,{})
            if target.get("name") in ("atexit","__cxa_atexit"):
                callback=registers.get("x0")
                if callback in elf.symbols:result.append(dict(site=i.address,target=callback,symbol=elf.symbols[callback]["name"]))
            for n in range(19):registers.pop("x"+str(n),None);registers.pop("w"+str(n),None)
        else:
            for written in i.regs_access()[1]:registers.pop(i.reg_name(written),None)
            if destination is not None and value is not None:registers[destination]=value
            if m in ("b","br","blr","ret","cbz","cbnz","tbz","tbnz") or m.startswith("b."):registers.clear()
    return result


def recover(nro_path, elf_path, output=None, entries=(), *, romfs=None, program=None, nca_tool=None, keyset=None):
    with Path(nro_path).open('rb') as stream:prefix=stream.read(0x200)
    if prefix.startswith(b'PFS0') or prefix[0x100:0x104]==b'HEAD':
        if romfs is not None:raise ValueError('Package assets must come from its selected Program; --romfs is for standalone NRO/NSO inputs')
        from .switch_package import recover_package
        return recover_package(nro_path,elf_path,output,entries,program=program,nca_tool=nca_tool,keyset=keyset)
    data = _read(nro_path)
    is_nso = data.startswith(b"NSO0")
    elf = ELF(elf_path)
    if is_nso:
        nro = read_nso(data, MEMORY // 2)
        image = matched_load_image(nro, elf)
    else:
        nro = _read_nro(data)
        # elf2nro writes its container header into the reserved crt0 area only.
        if elf.at(0,0x10)!=nro['data'][:0x10]:
            raise ValueError("ELF load bytes do not match this NRO crt0; refusing mismatched symbols")
        for s in elf.segments:
            start = max(s["address"], 0x80)
            end = s["address"] + len(s["data"])
            if end > nro["size"] or (start < end and elf.at(start, end - start) != nro["data"][start:end]):
                raise ValueError("ELF load bytes do not match this NRO; refusing mismatched symbols")
        if nro["asset_tail"]:
            from .switch_romfs import nro_romfs
            embedded=nro_romfs(nro['data'][nro['size']:])
            if romfs is not None and embedded is not None:raise ValueError('Select one RomFS source, embedded or explicitly supplied')
            if embedded is not None:romfs=embedded
        image = bytearray(nro["data"][:nro["size"]])
    from .switch_romfs import emit_assets
    asset_data=_read(romfs) if romfs is not None and not isinstance(romfs,bytes) else romfs
    asset_source,asset_report=emit_assets(asset_data,generate=output is not None)
    relocations = elf.relocations()
    if is_nso:
        rw = nro["segments"][2]
        if any(not rw["address"] <= address <= nro["size"] - 8 for address, _ in relocations):
            raise ValueError("NSO0 relocations must target initialized writable data")
    roots = [elf.all_symbols["main"]]
    for name in entries:
        if name not in elf.all_symbols:
            raise ValueError(f"Entry symbol not found: {name}")
        roots.append(elf.all_symbols[name])
    constructors = []
    finalizers = []
    omitted_sdk_initializers = []
    relocated = dict(relocations)
    for name in (".preinit_array", ".init_array", ".fini_array"):
        s = elf.by_name.get(name)
        if s:
            for offset in range(0, s[5], 8):
                addr = s[3] + offset
                target = relocated.get(addr, struct.unpack("<Q", elf.at(addr, 8))[0])
                f = elf.symbols.get(target)
                omitted=next((n for n in SDK_INITIALIZERS if elf.all_symbols.get(n)==target),None)
                if omitted:
                    # Host allocator/fatal exception ABI replaces guest unwind pools
                    # and GCC unwind registration. Application ctors still run.
                    omitted_sdk_initializers.append(omitted)
                    continue
                if not f:
                    raise ValueError(f"Constructor lacks a sized function symbol: {target:#x}")
                (finalizers if name==".fini_array" else constructors).append(target)
    todo = roots + constructors + finalizers
    functions = {}
    hooks = {}
    counts = Counter()
    indirect = []
    callbacks = []
    failures = []
    while todo:
        address = todo.pop()
        if address in functions or address in hooks:
            continue
        f = elf.symbols.get(address)
        if not f:
            failures.append(f"Direct target {address:#x} has no sized function symbol")
            continue
        if is_nso and (address == 0 or address + f["size"] > nro["segments"][0]["size"]):
            failures.append(f"NSO0 function outside executable load bytes: {f['name']}")
            continue
        if f["name"] in HOOKS:
            hooks[address] = f["name"]
            continue
        if address % 4 or f["size"] % 4:
            failures.append(f"Unaligned function: {f['name']}")
            continue
        raw = elf.at(address, f["size"])
        instructions = list(decoder().disasm(raw, address))
        if len(instructions) * 4 != len(raw):
            failures.append(f"Undecoded bytes in {f['name']}")
            continue
        try:
            code, calls, sites, metrics = emit_function(f"a64_fn_{address:x}", instructions)
        except UnsupportedARM64 as error:
            failures.append(f"{f['name']}: {error}")
            continue
        functions[address] = dict(**f, code=code, pcs=[i.address for i in instructions])
        referenced=callback_roots(instructions,elf,relocated)
        callbacks.extend(referenced)
        counts.update(metrics)
        indirect.extend(sites)
        todo.extend(calls)
        todo.extend(r["target"] for r in referenced)
    report = dict(schema="porttool.switch-aot/1", backend="arm64-static-c", cpu_interpreter=False,
                  abi="libnx-4-framebuffer", input_sha256=nro["sha256"],
                  input_format="switch-nso" if is_nso else "switch-nro",
                  symbols_sha256=hashlib.sha256(elf.data).hexdigest(),
                  status="blocked" if failures else "recovered", compiled=False, launched=False,
                  gameplay_tested=False, functions=[{k: v for k, v in f.items() if k not in ("code", "pcs")} for f in functions.values()],
                  imports=[dict(address=a, name=n) for a, n in sorted(hooks.items())],
                  instructions=dict(sorted(counts.items())), indirect_transfers=indirect,
                  unresolved=sorted(set(failures)), constructors=constructors, finalizers=finalizers,
                  omitted_sdk_initializers=omitted_sdk_initializers,
                  callbacks=callbacks,
                  romfs=asset_report,
                  tls_metadata_present=elf.tls,tls_access_supported=False,
                  limits=["Matching ELF function symbols required", "Single-threaded ARM64 integer/scalar FP and vector transfer subset",
                          "Default FP rounding only; FPCR/FPSR and full NEON arithmetic unsupported; C++ exceptions trap",
                          "Linear RGBA8888 libnx framebuffer; no NVN/deko3d/Horizon services",
                          "Indirect targets must have been explicitly recovered; unknown targets stop execution",
                          "Generated code, images, saves and executables contain local game data"])
    if output is None:
        return report
    output = Path(output).resolve()
    if output.exists() and any(output.iterdir()):
        raise ValueError("Recovery output must be a new or empty local directory")
    if failures:
        raise ValueError("ARM64 recovery blocked:\n" + "\n".join(report["unresolved"]))
    output.mkdir(parents=True, exist_ok=True)
    for address, addend in relocations:
        if address < 0 or address + 8 > len(image) or not 0 <= addend < MEMORY:
            raise ValueError("Relocation exceeds guest image/memory")
        struct.pack_into("<Q", image, address, BASE + addend)
    for path in TEMPLATES.iterdir():
        shutil.copyfile(path, output / path.name)
    (output/'assets.inc').write_text(asset_source,encoding='utf-8')
    # The generated image is local game data. Never include it in tool releases.
    chunks = ['/* PORTTOOL_PRIVATE_GAME_DATA: embedded local game image; do not exchange. */',
              f"static const unsigned char a64_image[{len(image)}]={{"]
    chunks.extend(",".join(str(b) for b in image[pos:pos + 32]) + "," for pos in range(0, len(image), 32))
    chunks.append("};")
    chunks.append(f"#define A64_IMAGE_SIZE {len(image)}u\n#define A64_IMAGE_END {nro['size'] + nro['bss']}u\n#define A64_TEXT_SIZE {nro['segments'][0]['size']}u\n#define A64_MAIN {roots[0]}ull")
    chunks.append("static const uint64_t a64_constructors[]={" + ",".join(str(v) for v in constructors + [0]) + "};")
    chunks.append("static const uint64_t a64_finalizers[]={" + ",".join(str(v) for v in finalizers + [0]) + "};")
    chunks.extend(f["code"] for _, f in sorted(functions.items()))
    chunks.append("static void a64_dispatch(A64 *c) { switch(c->pc-c->base) {")
    for addr, f in sorted(functions.items()):
        chunks.extend(f"case {pc}ull:" for pc in f["pcs"])
        chunks.append(f"a64_fn_{addr:x}(c);return;")
    for addr, name in sorted(hooks.items()):
        chunks.append(f'case {addr}ull:a64_import(c,"{name}");return;')
    chunks.append('default:a64_fail(c,"unrecovered control-flow target");}}')
    (output / "program.inc").write_text("\n".join(chunks) + "\n", encoding="utf-8")
    (output / "recovery.local.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    (output / ".gitignore").write_text("*\n", encoding="utf-8")
    return dict(report, output=str(output))


def _build_executable(target, host_os):
    if target == "web":
        return "game.js"
    return "game.exe" if target == "windows" or host_os == "nt" else "game"


def build(directory, target="headless", compiler=None):
    directory = Path(directory).resolve()
    if not (directory / "recovery.local.json").is_file():
        raise ValueError("Expected a local Switch recovery directory")
    if target not in ("windows", "headless", "web"):
        raise ValueError("Unknown Switch build target")
    executable = _build_executable(target, os.name)
    cc = compiler or ("emcc" if target == "web" else ("clang" if os.name == "nt" else "cc"))
    command = [cc, "-std=c11", "-O2", "-ffp-contract=off", "runtime.c", "-o", executable]
    if target == "windows":
        command += ["-luser32", "-lgdi32", "-lwinmm"]
    elif target == "web":
        command += ["--no-entry", "-sNO_EXIT_RUNTIME=1", "-sALLOW_MEMORY_GROWTH=1", "-sSTACK_SIZE=2097152", "-sSTACK_OVERFLOW_CHECK=2", "-sEXPORTED_FUNCTIONS=['_a64_web_start','_a64_web_tick','_a64_web_key','_a64_web_pixels','_a64_web_width','_a64_web_height','_a64_web_save','_a64_web_load','_a64_web_failed','_a64_web_error','_a64_web_diagnostics','_malloc','_free']", "-sEXPORTED_RUNTIME_METHODS=['ccall','FS','HEAPU8']", "-sFORCE_FILESYSTEM=1", "-sENVIRONMENT=web", "-sMODULARIZE=1", "-sEXPORT_NAME=PortToolGame", "-lidbfs.js"]
    else:
        command += ["-DA64_HEADLESS=1"]
        if os.name!="nt":command += ["-lm"]
    # Compile to fresh files. A successful no-op compiler must not validate a
    # stale executable from an earlier build, and failed rebuilds keep that file.
    source_hashes={}
    for path in sorted(directory.rglob('*')):
        if path.is_file() and path.suffix.lower() in ('.c','.h','.inc','.inl','.hpp') and not any(p.startswith('.') for p in path.relative_to(directory).parts):
            source_hashes[path.relative_to(directory).as_posix()]=hashlib.sha256(path.read_bytes()).hexdigest()
    build_id=hashlib.sha256(json.dumps(dict(sources=source_hashes,command=command,target=target,platform=sys.platform,machine=platform.machine()),sort_keys=True).encode()).hexdigest()
    command.append('-DA64_BUILD_ID="'+build_id+'"')
    logical_command=list(command)
    with tempfile.TemporaryDirectory(prefix='.porttool-build-',dir=directory) as temporary:
        stage=Path(temporary);command[command.index('-o')+1]=str(stage/executable)
        try:
            subprocess.run(command, cwd=directory, check=True)
        except subprocess.CalledProcessError as error:
            raise RuntimeError(f'Switch {target} compiler failed with exit code {error.returncode}') from None
        names=['game.js','game.wasm'] if target=='web' else [executable]
        for name in names:
            path=stage/name
            if not path.is_file() or path.is_symlink() or not path.stat().st_size:
                raise RuntimeError('Compiler did not produce the expected fresh output: '+name)
        if target=='web' and (stage/'game.wasm').read_bytes()[:4]!=b'\0asm':
            raise RuntimeError('Compiler output is not WebAssembly')
        if executable.endswith(".exe") and (stage/executable).read_bytes()[:2]!=b'MZ':
            raise RuntimeError('Compiler output is not a Windows executable')
        for name in names:os.replace(stage/name,directory/name)
    report = json.loads((directory / "recovery.local.json").read_text(encoding="utf-8"))
    if target=="web":
        (directory/"build-id.js").write_text('window.PORTTOOL_BUILD_ID='+json.dumps(report['input_sha256'])+';\n',encoding='utf-8')
    report.update(status="compiled", compiled=True, target=target, executable=executable, build_command=logical_command,build_id=build_id,source_hashes=source_hashes)
    (directory / f"build-{target}.local.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    return dict(output=str(directory / executable), status="compiled", launched=False, gameplay_tested=False)

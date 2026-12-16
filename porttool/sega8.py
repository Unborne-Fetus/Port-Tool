"""Reviewed static Z80 build for a limited linear Master System/Game Gear cartridge."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

from .z80 import inspect_z80
from .z80board import emit_z80_board

_SUPPORT = Path(__file__).resolve().parent / "templates" / "sega8"
_EXPORTS = ("init","frame","pixels","audio","width","height")


def _run(command, directory, log):
    try:
        proc = subprocess.run([str(x) for x in command], cwd=directory, stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,stderr=subprocess.STDOUT,encoding="utf-8",errors="replace",timeout=180)
    except subprocess.TimeoutExpired as e:
        raise ValueError("Local static Sega 8-bit build timed out") from e
    if proc.stdout and log:
        log(proc.stdout.rstrip())
    if proc.returncode:
        raise ValueError(f"Local static console build failed ({proc.returncode}): {proc.stdout[-480:]}")


def build_sega8(source, expected_sha256, output, target, compiler, *, entries=(0,), halt_resumes=(),
                sdl_include=None, sdl_library=None, sdl_runtime=None, log=None):
    """Translate a reviewed cartridge, reject unknown code, build local native or web output."""
    source = Path(source)
    if source.is_symlink() or not source.is_file() or source.stat().st_size not in (32768,49152):
        raise ValueError("Select a regular 32 or 48 KiB linear cartridge")
    raw = source.read_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    if digest != expected_sha256:
        raise ValueError("Cartridge does not match the reviewed SHA-256")
    header = raw[0x7ff0:0x8000]
    area = header[15] >> 4
    size_id = {32768:12,49152:13}
    if header[:8] != b"TMR SEGA" or area not in (3,4,5,6,7) or header[15]&15!=size_id[len(raw)]:
        raise ValueError("No recognized Master System or Game Gear header with matching cartridge size")
    console = "game-gear" if area>=5 else "master-system"
    if target not in ("native","web"):
        raise ValueError("Expected native or web console build target")
    executable = shutil.which(compiler) if not Path(compiler).is_absolute() else compiler
    if not executable or not Path(executable).is_file():
        raise ValueError("Configure a trusted local compiler")
    executable = Path(executable).resolve()
    cc = [executable,"cc"] if executable.stem.lower()=="zig" else [executable]
    if target=="native" and (not sdl_include or not sdl_library):
        raise ValueError("Native Sega 8-bit builds need explicit SDL2 headers and library")
    destination = Path(output).absolute()
    if destination.exists() or destination.is_symlink() or not destination.parent.is_dir():
        raise ValueError("Choose a new output directory under an existing parent")
    if 0 not in entries:
        raise ValueError("Reviewed cartridge entries must include reset address 0")
    with tempfile.TemporaryDirectory(prefix=".static-sega8-", dir=destination.parent) as d:
        stage=Path(d); mapped=stage/"map"; mapped.mkdir(); package=stage/"package";package.mkdir()
        memory=raw+b"\xff"*(65536-len(raw))
        image_hash=hashlib.sha256(memory).hexdigest()
        (mapped/"cpu-main.bin").write_bytes(memory)
        (mapped/"chip-map.json").write_text(json.dumps(
            {"schema":"porttool.arcade-z80-map/1","cpus":[{"cpu":"main","sha256":image_hash,
                                                          "mapped_ranges":[[0,len(raw)]]}]}),encoding="utf-8")
        flow=inspect_z80(mapped,"main",list(entries),halt_resumes=list(halt_resumes))
        if flow["unresolved"] or flow["limit_reached"]:
            raise ValueError(f"Strict Sega 8-bit flow review failed: {flow['unresolved'][:3] or 'instruction limit'}")
        recipe=stage/"review.json"
        recipe.write_text(json.dumps({"schema":"porttool.arcade-z80-board/1","cpus":[{
            "cpu":"main","image_sha256":image_hash,"entries":entries,"index_halves":False,"word_tables":[],
            "halt_resumes":halt_resumes}]}),encoding="utf-8")
        src=stage/"src"
        translated=emit_z80_board(mapped,recipe,src)["cpus"][0]
        if translated["unsupported_sites"] or translated["unresolved_flow"]:
            raise ValueError(f"Strict Sega 8-bit static C gate found unsupported code: {translated['unsupported_sites'][:8]}")
        with (src/"cartridge.h").open("x",encoding="ascii") as f:
            f.write(f"#define ROM_SIZE {len(raw)}\n#define SEGA8_GG {int(console=='game-gear')}\n")
            f.write("static const unsigned char rom[ROM_SIZE]={\n")
            for pos in range(0,len(raw),32):
                f.write(",".join(f"0x{x:02x}" for x in raw[pos:pos+32])+",\n")
            f.write("};\n")
        common=["-std=c11","-O2","-ffreestanding","-fno-builtin","-I"+str(src),src/"cpu-main.c",_SUPPORT/"host.c"]
        if target=="web":
            _run([*cc,"--target=wasm32-freestanding" if len(cc)>1 else "--target=wasm32",
                  "-nostdlib","-Wl,--no-entry","-Wl,--export-memory",
                  *("-Wl,--export=sega8_"+f for f in _EXPORTS),*common,
                  "-o",package/"game.wasm"],stage,log)
            for item in ("index.html","player.js"):
                shutil.copyfile(_SUPPORT/item,package/item)
        else:
            include=Path(sdl_include).resolve(strict=True)
            library=Path(sdl_library).resolve(strict=True)
            windows=os.name=="nt" or library.name.lower().endswith((".lib",".dll.a"))
            name="Sega8Player.exe" if windows else "Sega8Player"
            if windows:
                if not sdl_runtime:
                    raise ValueError("Include the matching trusted SDL2.dll for a Windows build")
                dll=Path(sdl_runtime).resolve(strict=True)
                if not dll.is_file() or dll.name.casefold()!="sdl2.dll":
                    raise ValueError("Expected a regular SDL2.dll")
                shutil.copyfile(dll,package/"SDL2.dll")
                shutil.copyfile(_SUPPORT/"LICENSE.SDL2.txt",package/"LICENSE.SDL2.txt")
            _run([*cc,*common,"-I"+str(include),_SUPPORT/"native.c",library,"-o",package/name],stage,log)
        report={"schema":"porttool.sega8-static-build/1","console":console,"target":target,
                "rom_sha256":digest,"translated_sites":translated["translated_sites"],"compiled":True,
                "cpu_interpreter":False,"gameplay_verified":False,"artifacts":sorted(p.name for p in package.iterdir()),
                "scope":"Reviewed linear cartridges; limited mode 4, frame timing, I/O and PSG. No banks, BIOS, saves or FM audio."}
        (package/"build.json").write_text(json.dumps(report,indent=2)+"\n",encoding="utf-8")
        if destination.exists() or destination.is_symlink():
            raise ValueError("Output became occupied")
        package.rename(destination)
    return report

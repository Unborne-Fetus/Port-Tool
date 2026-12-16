"""Reviewed PlayChoice game-chip import and static mapper-0 player build.

This does not simulate the cabinet BIOS, coin/timer logic, or protection PROM,
or interpret 6502 instructions. Game and ROM-derived data remain local.
"""
from pathlib import Path
import hashlib
import os
import re
import shutil
import stat
import subprocess
import tempfile
import zipfile


class Mapper0Error(ValueError):
    """Invalid input or a failed local static build."""


_SUPPORT = Path(__file__).resolve().parent / "mapper0_support"
_SOURCES = ("cpu", "video", "render", "apu", "sound", "state", "debug_chr")
_STRICT_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}\Z")
_HASH = re.compile(r"[0-9a-f]{64}\Z")


def _sha(data):
    return hashlib.sha256(data).hexdigest()


def _hash(value):
    return isinstance(value, str) and _HASH.fullmatch(value) is not None


def _validated(profile):
    if not isinstance(profile, dict) or profile.get("schema") != "porttool.mapper0-chips/1":
        raise Mapper0Error("Expected reviewed mapper-0 profile schema porttool.mapper0-chips/1")
    if set(profile) != {"schema", "chips", "cart_sha256", "runtime_sha256"}:
        raise Mapper0Error("Unexpected or missing mapper-0 profile fields")
    if not _hash(profile["cart_sha256"]):
        raise Mapper0Error("Missing reviewed cartridge SHA-256")
    hashes = profile["runtime_sha256"]
    if not isinstance(hashes, dict) or set(hashes) != {"compiler", "runtime", "map", "native_routines"} or not all(map(_hash, hashes.values())):
        raise Mapper0Error("Reviewed compiler, runtime, map and native-routine SHA-256 values are required")
    chips = profile["chips"]
    if not isinstance(chips, list) or not 2 <= len(chips) <= 16:
        raise Mapper0Error("A profile needs 2–16 reviewed chips")
    roles, names = [], set()
    for chip in chips:
        if not isinstance(chip, dict) or set(chip) != {"member", "role", "size", "sha256"}:
            raise Mapper0Error("Malformed mapper-0 chip entry")
        name, role, size = chip["member"], chip["role"], chip["size"]
        if not isinstance(name,str) or not _STRICT_NAME.fullmatch(name) or name.casefold() in names:
            raise Mapper0Error("Chip names must be unique safe ZIP basenames")
        names.add(name.casefold())
        if role not in ("prg", "chr", "cabinet"):
            raise Mapper0Error("Unsupported mapper-0 chip role")
        if type(size) is not int or not 1 <= size <= 32768 or not _hash(chip["sha256"]):
            raise Mapper0Error("Invalid chip size or SHA-256")
        if (role == "prg" and size != 32768) or (role == "chr" and size != 8192):
            raise Mapper0Error("This adapter supports the 32 KiB PRG + 8 KiB CHR mapper-0 shape only")
        roles.append(role)
    if roles.count("prg") != 1 or roles.count("chr") != 1:
        raise Mapper0Error("Expected exactly one PRG chip and exactly one CHR chip")
    return chips


def read_mapper0_cart(archive, reviewed_profile):
    """Return locally approved PRG+CHR bytes and a metadata-only chip receipt."""
    checked = []
    parts = {}
    try:
        with zipfile.ZipFile(archive) as source:
            infos = source.infolist()
            if len(infos) > 512:
                raise Mapper0Error("Too many ZIP members for a mapper-0 chip set")
            for chip in _validated(reviewed_profile):
                name, size = chip["member"], chip["size"]
                matching = [i for i in infos if i.filename.casefold() == name.casefold()]
                if len(matching) != 1 or matching[0].filename != name:
                    raise Mapper0Error(f"Missing or ambiguous reviewed chip: {name}")
                info = matching[0]
                if info.file_size != size or info.is_dir() or stat.S_ISLNK(info.external_attr >> 16) or info.flag_bits & 1:
                    raise Mapper0Error(f"Wrong size or unsupported chip entry: {name}")
                with source.open(info) as reader:
                    data = reader.read(size + 1)
                if len(data) != size or _sha(data) != chip["sha256"]:
                    raise Mapper0Error(f"Chip SHA-256 mismatch: {name}")
                checked.append(dict(chip))
                if chip["role"] != "cabinet":
                    parts[chip["role"]] = data
    except (OSError, zipfile.BadZipFile, NotImplementedError, RuntimeError) as e:
        raise Mapper0Error(f"Cannot open verified local ZIP: {e}") from e
    cart = parts["prg"] + parts["chr"]
    if _sha(cart) != reviewed_profile["cart_sha256"]:
        raise Mapper0Error("Reconstructed cartridge SHA-256 does not match reviewed profile")
    return cart, checked


def _run(args, timeout, log, cwd):
    try:
        process = subprocess.run([str(x) for x in args], cwd=cwd, stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace",
            timeout=timeout, check=False)
    except subprocess.TimeoutExpired as exc:
        raise Mapper0Error("Static build timed out") from exc
    except OSError as exc:
        raise Mapper0Error("Could not start the configured local build tool") from exc
    if log:
        for line in process.stdout.splitlines():
            log(line)
    if process.returncode:
        raise Mapper0Error(f"Local build tool exited with status {process.returncode}: {process.stdout[-480:].strip()}")


def build_mapper0(archive, reviewed_profile, trusted_runtime, output, target, log=None, *,
        node="node", cc="cc", sdl_include=None, sdl_library=None, sdl_runtime=None):
    """Build a new local web or native package; never upload or run its output.

    The caller supplies the reviewed local nathsou/smb support checkout with
    porttool-recompiler.mjs, porttool-runtime.wasm, porttool-selected.map,
    porttool-native-routines.txt, upstream codegen/, web/ and LICENSE.
    The native target uses a GCC-compatible C11 compiler and explicit SDL2
    headers/library; Windows packages also require the matching SDL2.dll.
    """
    if target not in ("native","web"):
        raise Mapper0Error("Expected native or web mapper-0 target")
    if target == "native" and (not sdl_include or not sdl_library):
        raise Mapper0Error("Configure trusted SDL2 include directory and library for the native player")
    cart, chips = read_mapper0_cart(archive, reviewed_profile)
    runtime = Path(trusted_runtime).resolve(strict=True)
    destination = Path(output).absolute()
    if destination.exists() or destination.is_symlink():
        raise Mapper0Error("Mapper-0 output destination must not exist")
    destination.parent.mkdir(parents=True, exist_ok=True)
    filenames = {"compiler": "porttool-recompiler.mjs", "runtime": "porttool-runtime.wasm",
                 "map": "porttool-selected.map", "native_routines": "porttool-native-routines.txt"}
    if not (runtime / "LICENSE").is_file():
        raise Mapper0Error("Trusted upstream runtime LICENSE is missing")
    for key,name in filenames.items():
        item = runtime/name
        if not item.is_file() or item.stat().st_size > 16*1024*1024 or _sha(item.read_bytes()) != reviewed_profile["runtime_sha256"][key]:
            raise Mapper0Error(f"Trusted mapper-0 {key} failed the reviewed SHA-256 check")
    with tempfile.TemporaryDirectory(prefix=".mapper0-", dir=destination.parent) as tmp:
        stage = Path(tmp)
        support, generated, package = stage/"support",stage/"generated",stage/"package"
        for p in (support/"web",generated,package):
            p.mkdir(parents=True)
        for name in filenames.values():
            shutil.copyfile(runtime/name,support/name)
        for name in ("link.js","cartridge.js"):
            shutil.copyfile(runtime/"web"/name,support/"web"/name)
        (support/"web"/"package.json").write_text('{"type":"module"}\n',encoding="utf-8")
        local_cart = package/"cabinet-cart.bin"
        local_cart.write_bytes(cart)
        _run([node,_SUPPORT/"recompile.mjs",support,local_cart,generated],60,log,stage)
        if target == "web":
            shutil.copyfile(generated/"game.wasm",package/"game.wasm")
            shutil.copyfile(support/"porttool-runtime.wasm",package/"runtime.wasm")
            for name in ("link.js","cartridge.js"):
                shutil.copyfile(support/"web"/name,package/name)
            for name in ("index.html","player.js"):
                shutil.copyfile(_SUPPORT/name,package/name)
        else:
            include = Path(sdl_include).resolve(strict=True)
            library = Path(sdl_library).resolve(strict=True)
            windows = os.name == "nt" or library.name.lower().endswith((".dll.a", ".lib"))
            target_name = "Mapper0Player.exe" if windows else "Mapper0Player"
            if windows:
                if not sdl_runtime:
                    raise Mapper0Error("Provide the matching SDL2.dll for a Windows mapper-0 package")
                dll = Path(sdl_runtime).resolve(strict=True)
                if not dll.is_file() or dll.name.casefold() != "sdl2.dll":
                    raise Mapper0Error("Expected the configured Windows SDL2.dll")
                shutil.copyfile(dll, package/"SDL2.dll")
                shutil.copyfile(_SUPPORT/"LICENSE.SDL2.txt", package/"LICENSE.SDL2.txt")
            lib = runtime/"codegen"/"lib"
            _run([cc,"-std=c11","-O2","-I"+str(generated),"-I"+str(lib),"-I"+str(include),
                "-o",package/target_name, _SUPPORT/"player.c",generated/"code.c",generated/"data.c",
                *(lib/(name+".c") for name in _SOURCES), runtime/"codegen"/"native"/"display.c",
                library,"-lm"],180,log,stage)
        shutil.copyfile(runtime/"LICENSE",package/"LICENSE.upstream.txt")
        product = sorted(p.name for p in package.iterdir())
        if destination.exists() or destination.is_symlink():
            raise Mapper0Error("Output became occupied during the build")
        package.rename(destination)
    return {"target": target, "scope": "game-only; cabinet BIOS, menu, credits and timer are not emulated",
            "cart_sha256": reviewed_profile["cart_sha256"], "chips": chips, "files": product}

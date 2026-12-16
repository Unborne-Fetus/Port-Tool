"""Opt-in real homebrew proof. All source/binaries/pixels/saves stay in scratch.

Only the final metadata receipt may be uploaded. This is deliberately separate
from the unit suite and from every production game's port/build directory.
"""
from __future__ import annotations
import argparse
import ctypes
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from porttool.switch_arm64 import recover, build, pack_nro
from switch_sdk import fetch

SNAKE = dict(url="https://github.com/samjones246/snake-nx.git",
             commit="f417ed0311a2563025acd66ed05bf1053ec91c92", license="MIT")
BLOCKS = dict(url="https://github.com/BernardoGiordano/2048.git",
              commit="d282ee4e5e77475b33606c7b994ad2629d78c795", license="MIT")


def clone_source(recipe, directory):
    if not directory.exists():
        subprocess.run(["git", "init", "-q", str(directory)], check=True)
        subprocess.run(["git", "-C", str(directory), "fetch", "-q", "--depth=1", recipe["url"], recipe["commit"]], check=True)
        subprocess.run(["git", "-C", str(directory), "checkout", "-q", "--detach", "FETCH_HEAD"], check=True)
    actual = subprocess.check_output(["git", "-C", str(directory), "rev-parse", "HEAD"], text=True).strip()
    if actual != recipe["commit"] or subprocess.check_output(["git", "-C", str(directory), "status", "--porcelain"], text=True).strip():
        raise ValueError("Homebrew source is not the pinned, unchanged upstream input")


def compile_switch(source, sdk, output, compiler="clang", linker="ld.lld"):
    output.mkdir(parents=True, exist_ok=True)
    include = sdk / "devkitA64/aarch64-none-elf/include"
    lib = sdk / "devkitA64/aarch64-none-elf/lib/pic"
    gcc = sdk / "devkitA64/lib/gcc/aarch64-none-elf/15.2.0/pic"
    # GNU ld accepts libnx's software-TLS layout without a PT_TLS header. LLD
    # requires that metadata even though the NRO loader does not consume it.
    script = (sdk / "libnx/switch.ld").read_text()
    script = script.replace("dyn    PT_DYNAMIC;", "dyn    PT_DYNAMIC;\n\ttls PT_TLS FLAGS(4);")
    for section, following in ((".tdata", "PROVIDE_HIDDEN( __tdata_lma"), (".tbss", ".bss")):
        start = script.index("\n\t" + section + " :")
        stop = script.index(following, start)
        part = script[start:stop]
        if part.count("} :data") != 1:
            raise ValueError("Pinned libnx TLS linker layout changed")
        script = script[:start] + part.replace("} :data", "} :data :tls") + script[stop:]
    linker_script = output / "switch-clang.ld"
    linker_script.write_text(script)
    objects = []
    sources=sorted((source/"source").glob("*.c"))+sorted((source/"source").glob("*.cpp"))
    cxx=any(path.suffix==".cpp" for path in sources)
    for path in sources:
        obj = output / (path.stem + ".o")
        flags=["-fno-exceptions","-fno-rtti","-std=gnu++11","-nostdinc++","-isystem",str(include/"c++/15.2.0"),"-isystem",str(include/"c++/15.2.0/aarch64-none-elf")] if path.suffix==".cpp" else ["-mgeneral-regs-only"]
        command = [compiler, "--target=aarch64-none-elf", "-march=armv8-a", "-fPIC", "-O2", "-g", "-ffunction-sections", "-fdata-sections", "-fno-vectorize", "-fno-slp-vectorize", "-D__SWITCH__", "-I" + str(sdk / "libnx/include"), "-I"+str(source/"include"), *flags, "-isystem",str(include), "-c", str(path), "-o", str(obj)]
        subprocess.run(command, check=True)
        objects.append(obj)
    for path in sorted((source/'source').glob('*.s')):
        obj=output/(path.stem+'.o')
        subprocess.run([compiler,'--target=aarch64-none-elf','-c',str(path),'-o',str(obj)],check=True)
        objects.append(obj)
    for path in sorted((source/"data").glob("*")):
        if not path.is_file() or not __import__('re').fullmatch(r'[A-Za-z0-9_.]+',path.name):
            raise ValueError("Proof data must have safe, simple file names")
        name=path.name.replace('.','_');asm=output/(name+'.s');obj=output/(name+'.o')
        asm.write_text('.section .rodata\n.balign 8\n.global '+name+'\n'+name+':\n.incbin "'+path.as_posix()+'"\n')
        subprocess.run([compiler,"--target=aarch64-none-elf","-c",str(asm),"-o",str(obj)],check=True)
        objects.append(obj)
    elf = output / "homebrew.elf"
    candidates=[linker,'ld.lld-20','ld.lld-19','ld.lld-18','ld.lld-17','lld','lld-link']
    if os.environ.get('EMSDK'):
        candidates.append(str(Path(os.environ['EMSDK'])/'upstream/bin'/('lld.exe' if os.name=='nt' else 'lld')))
    universal=next((shutil.which(name) for name in candidates if shutil.which(name)),None)
    if not universal:
        raise ValueError("Install full LLVM with the LLD ELF linker")
    # Resolve the executable's full filename, including .exe on Windows.
    linker_command=[universal,'-flavor','gnu']
    libraries=([lib/"libstdc++.a"] if cxx else [])+[sdk/"libnx/lib/libnx.a",lib/"libc.a",lib/"libm.a",lib/"libsysbase.a",gcc/"libgcc.a"]
    command = [*linker_command, "-m", "aarch64elf", "-pie", "--no-dynamic-linker", "--gc-sections", "--no-undefined", "-z", "text", "--build-id=sha1", "-u", "_start", "-u", "main", "-T", str(linker_script), str(gcc / "crti.o"), str(gcc / "crtbegin.o"), *map(str, objects), "--start-group", *map(str,libraries), "--end-group", str(gcc / "crtend.o"), str(gcc / "crtn.o"), "-o", str(elf)]
    subprocess.run(command, check=True)
    nro = output / "homebrew.nro"
    pack_nro(elf, nro)
    return nro, elf


def run_game(port, name, arguments, timeout=45, data_dir=None):
    exe = port / ("game.exe" if os.name == "nt" else "game")
    trace = port.parent / (name + ".jsonl")
    data_dir=data_dir or port.parent/"saves";data_dir.mkdir(parents=True,exist_ok=True)
    command = [str(exe), "--trace", str(trace), "--data-dir", str(data_dir), *arguments]
    result = subprocess.run(command, capture_output=True, text=True, timeout=timeout)
    if result.returncode:
        raise RuntimeError(f"Local game run failed ({result.returncode}): {result.stderr[-2000:]}")
    summary = json.loads(result.stdout.strip().splitlines()[-1])
    rows = [json.loads(line) for line in trace.read_text().splitlines()]
    return summary, rows


def snake_gameplay(port):
    script = port.parent / "gameplay-input.txt"
    script.write_text("1 2000\n2 0\n50 4000\n51 0\n70 800\n71 0\n90 800\n91 0\n100 8000\n101 0\n")
    summary, rows = run_game(port, "gameplay", ["--frames", "280", "--input", str(script), "--fast"])
    by_tick = {row["tick"]: row for row in rows}
    first, moved, eaten = by_tick[2], by_tick[31], by_tick[69]
    checks = dict(
        original_framebuffer_drawn=first["green"] > 0 and first["red"] > 0,
        direction_changes_move_snake=moved["green_bounds"] != first["green_bounds"],
        food_eaten_and_snake_grows=eaten["green"] > moved["green"] and eaten["red_bounds"] != first["red_bounds"],
        guest_score_digits_change=eaten["top_hash"] != first["top_hash"],
        pause_stops_game_updates=by_tick[75]["frames"] == by_tick[89]["frames"] and by_tick[75]["hash"] == by_tick[89]["hash"],
        resume_continues_updates=by_tick[120]["frames"] > by_tick[92]["frames"],
        wall_collision_stops_gameplay=by_tick[240]["frames"] == by_tick[280]["frames"] and by_tick[170]["frames"] < by_tick[240]["frames"],
        no_guest_trap=summary["status"] == "exited",
        original_game_is_silent=summary["audio_buffers"] == 0,
    )
    if os.name == "nt":
        checks["win32_window_presents_game"] = summary["window"] and summary["presented"] > 100
    if not all(checks.values()):
        raise AssertionError(checks)
    return checks, summary


def blocks_gameplay(port):
    import struct
    data=port.parent/'saves';state=data/'switch/2048/state'
    initial,first=run_game(port,'initial',['--frames','3','--seed-time','333','--fast'])
    original=state.read_bytes();values=struct.unpack('<17I',original)
    script=port.parent/'merge-input.txt';script.write_text('1 4000\n2 0\n3 2000\n4 0\n5 1000\n6 0\n7 8000\n8 0\n')
    summary,moved=run_game(port,'merge',['--frames','10','--seed-time','333','--input',str(script),'--fast'])
    merged=state.read_bytes();merged_values=struct.unpack('<17I',merged)
    reopened,restored=run_game(port,'reopen',['--frames','3','--seed-time','333','--fast'])
    loss_dir=port.parent/'loss-save';loss_path=loss_dir/'switch/2048/state';loss_path.parent.mkdir(parents=True,exist_ok=True)
    losing=[2 if (r+c)%2==0 else 4 for r in range(4) for c in range(4)]+[100]
    loss_bytes=struct.pack('<17I',*losing);loss_path.write_bytes(loss_bytes)
    loss_script=port.parent/'loss-input.txt';loss_script.write_text('1 4000\n2 0\n')
    _,lost=run_game(port,'loss',['--frames','5','--seed-time','333','--input',str(loss_script),'--fast'],data_dir=loss_dir)
    loss_unchanged=loss_path.read_bytes()==loss_bytes
    reset_script=port.parent/'reset-input.txt';reset_script.write_text('1 2\n2 0\n')
    _,reset=run_game(port,'restart',['--frames','4','--seed-time','333','--input',str(reset_script),'--fast'],data_dir=loss_dir)
    reset_values=struct.unpack('<17I',loss_path.read_bytes())
    win_dir=port.parent/'win-save';win_path=win_dir/'switch/2048/state';win_path.parent.mkdir(parents=True,exist_ok=True)
    win_path.write_bytes(struct.pack('<17I',2048,*([0]*16)))
    _,won=run_game(port,'win',['--frames','3','--seed-time','333','--fast'],data_dir=win_dir)
    checks=dict(original_font_and_grid_rendered=first[1]['hash']!=first[0]['hash'],
                initial_board_has_two_tiles=sum(v>0 for v in values[:16])==2 and values[16]==0,
                directions_move_and_merge_tiles=merged!=original and merged_values[16]>0 and max(merged_values[:16])>=4,
                guest_score_text_changes=moved[-1]['top_hash']!=first[-1]['top_hash'],
                original_save_file_is_68_bytes=len(merged)==68,
                original_save_reloads_same_gameplay=restored[-1]['hash']==moved[-1]['hash'] and state.read_bytes()==merged,
                loaded_losing_board_rejects_moves=loss_unchanged,
                restart_button_resets_game=sum(v>0 for v in reset_values[:16])==2 and reset_values[16]==0,
                loaded_win_and_loss_titles_render=won[-1]['top_hash']!=first[-1]['top_hash'] and lost[-1]['top_hash']!=first[-1]['top_hash'],
                no_guest_trap=summary['status']=='exited',original_game_is_silent=summary['audio_buffers']==0)
    if os.name=='nt':checks['win32_window_presents_game']=summary['window'] and summary['presented']>=10
    if not all(checks.values()):raise AssertionError(checks)
    return checks,summary


def save_gameplay(port):
    script = port.parent / "save-input.txt"
    script.write_text("1 2000\n2 0\n")
    summary, rows = run_game(port, "save-restore", ["--frames", "80", "--input", str(script), "--save-at", "20", "--load-at", "50", "--fast"])
    saved = next(r for r in rows if r["tick"] == 20)
    copies = [r for r in rows if r["tick"] == 20]
    check = summary["saves_written"] == 1 and summary["saves_loaded"] == 1 and len(copies) >= 2 and copies[0]["hash"] == copies[1]["hash"] and any(r["hash"] != saved["hash"] for r in rows if 35 < r["tick"] < 50)
    if not check:
        raise AssertionError("The game did not restore the saved gameplay framebuffer")
    return {"host_save_state_restores_gameplay": True, "save_kind": "Build-bound host snapshot; original Snake has no save feature"}


def windows_keyboard(port):
    """Exercise real Win32 keyboard messages, separate from deterministic HID scripts."""
    if os.name != "nt":
        return {"native_keyboard": "not tested on this host"}
    from ctypes import wintypes
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    user32.FindWindowW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR]
    user32.FindWindowW.restype = wintypes.HWND
    user32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
    trace = port.parent / "keyboard.jsonl"
    proc = subprocess.Popen([str(port / "game.exe"), "--frames", "55", "--trace", str(trace), "--seed-time","333", "--data-dir", str(port.parent / "keyboard-saves")], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    deadline = time.monotonic() + 15
    window = None
    while time.monotonic() < deadline and proc.poll() is None:
        window = user32.FindWindowW("PortToolARM64", None)
        if window and trace.exists() and len(trace.read_text().splitlines()) >= 3:
            break
        time.sleep(.03)
    if not window:
        proc.kill()
        raise AssertionError("Windows game window not found")
    user32.PostMessageW(window, 0x100, 0x26, 0)  # Up key down
    time.sleep(.10)
    user32.PostMessageW(window, 0x101, 0x26, 0)  # Up key up
    stdout, stderr = proc.communicate(timeout=20)
    if proc.returncode:
        raise RuntimeError(stderr)
    summary = json.loads(stdout.strip().splitlines()[-1])
    rows = [json.loads(line) for line in trace.read_text().splitlines()]
    if summary["keyboard_events"] < 2 or not any(r["buttons"] & (1 << 13) for r in rows) or rows[-1]["hash"] == rows[2]["hash"]:
        raise AssertionError("Native Windows keyboard input did not change game pixels")
    return {"native_keyboard_changes_gameplay": True}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scratch", type=Path, required=True)
    parser.add_argument("--receipt", type=Path, required=True)
    parser.add_argument("--target", choices=["windows", "headless"], default="windows")
    parser.add_argument("--nro", type=Path)
    parser.add_argument("--symbols", type=Path)
    parser.add_argument("--sdk", type=Path)
    parser.add_argument("--title",choices=['snake','2048'],default='snake')
    args = parser.parse_args()
    scratch = args.scratch.resolve()
    # Refuse a proof directory inside the repository or a release/artifact tree.
    repo = Path(__file__).resolve().parents[1]
    if scratch.is_relative_to(repo) or repo.is_relative_to(scratch):
        raise ValueError("Game scratch must be outside the Port Tool repository")
    scratch.mkdir(parents=True, exist_ok=True)
    if args.nro and args.symbols:
        nro, elf = args.nro, args.symbols
    else:
        source = scratch / "upstream"
        clone_source(SNAKE if args.title=='snake' else BLOCKS, source)
        sdk = fetch(args.sdk or scratch / "sdk")
        nro, elf = compile_switch(source, sdk, scratch / "switch-input")
    port = scratch / "port"
    recovery = recover(nro, elf, port)
    compiler = "clang" if os.name == "nt" else "cc"
    build(port, args.target, compiler)
    checks, summary = snake_gameplay(port) if args.title=='snake' else blocks_gameplay(port)
    saves = save_gameplay(port) if args.title=='snake' else {'save_kind':'Original game filesystem save, including process restart'}
    keyboard = windows_keyboard(port)
    # No input paths, raw traces, screenshots, strings, code or saves in receipt.
    receipt = dict(schema="porttool.switch-proof/1", title="snake-nx" if args.title=='snake' else '2048', upstream=SNAKE if args.title=='snake' else BLOCKS,
                   target=args.target, input_sha256=recovery["input_sha256"],
                   symbols_sha256=recovery["symbols_sha256"], cpu_interpreter=False,
                   analyzed=True, recovered=True, compiled=True, launched=True,
                   gameplay_tested=True, checks=checks, saves=saves, keyboard=keyboard,
                   summary=summary, audio="Original title has no audio calls; audio runtime not game-validated",
                   general_switch_compatibility=False, second_title="see separate proof receipt", web="see separate browser proof receipt",
                   omitted_sdk_initializers=recovery['omitted_sdk_initializers'],
                   callbacks=recovery['callbacks'],
                   input_provenance="Provided local NRO/ELF; source pin not reverified" if args.nro else "Pinned unchanged upstream built for Switch, then statically recompiled")
    args.receipt.parent.mkdir(parents=True, exist_ok=True)
    args.receipt.write_text(json.dumps(receipt, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(receipt, indent=2))


if __name__ == "__main__":
    main()

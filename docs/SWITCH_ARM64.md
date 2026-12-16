# Experimental Switch homebrew ports

This backend translates reachable integer ARM64 functions from a **local NRO
and its matching, unstripped ELF** into editable C. The executable contains the
recovered image and does not need the NRO at runtime. There is no opcode decoder,
console CPU interpreter, JIT, or dynamic CPU fallback in the output.

The runtime replaces a documented subset of the libnx ABI. It starts at `main`
after running application constructors; it does not run Horizon's boot/service
initialization. It supports one linear RGBA8888 framebuffer, one keyboard-backed
pad, a bounded guest heap, local file IO, build-bound host save states, and an
experimental signed 16-bit stereo 48 kHz PCM output path. It does not implement
NVN, deko3d, Vulkan command translation, multiple threads, RomFS, accounts,
network services, retail package decryption, floating point, or NEON.

NRO detection, successful source recovery, compilation, launch, and gameplay
testing are separate results. Each build receipt starts with gameplay unverified.
Do not infer another game's compatibility from a successful proof.

## Local workflow

Install Python 3.11+, Port Tool's dependencies, full LLVM/Clang, and the Windows
SDK/Visual C++ build tools. Run native builds from a developer terminal. Game
source, SDKs, NROs, ELFs, generated images, executables, pixels, and saves belong
in a local directory outside the Port Tool repository.

```powershell
python -m porttool inspect-switch C:\Local\homebrew.nro --symbols C:\Local\homebrew.elf
python -m porttool recompile-switch C:\Local\homebrew.nro --symbols C:\Local\homebrew.elf --output C:\Local\port
python -m porttool build-switch C:\Local\port --target windows --compiler clang
C:\Local\port\game.exe
```

The output directory must be new or empty. `program.inc` contains the statically
lowered game functions and initial image. `runtime.c`, `cpu.h`, and `host.c` are
the host implementation. Unsupported instructions, missing direct targets,
unrecovered indirect targets, invalid guest memory, and executable-memory writes
stop explicitly. Dynamic code has no fallback. A compiled loop that fails to
reach a host boundary also stops with a budget error.

The usual desktop workflow also accepts an NRO: Analyze it, set **Symbols path**
to the matching ELF, Recover, then Build native. `tools.cc` can name Clang's full
path. The generated-source manifest is checked when normal project Build stages
its inputs. For deliberate edits to a recovered local port, use `build-switch`
directly. Returned Site patches remain review-only; neither path applies them.

Input verification compares ELF load bytes to the NRO, excluding only the NRO
header area reserved by libnx crt0. The ELF's RELATIVE and packed RELR relocations
are resolved at build time. Sized function symbols establish direct-call
boundaries. Indirect targets outside recovered functions must be supplied as
additional `--entry SYMBOL` roots; unknown targets fail at runtime. The ABI
layouts are the pinned libnx 4.x layouts used by the proof, not inferred support
for arbitrary SDK versions.

## Controls and local storage

| Host control | Switch input / host action |
| --- | --- |
| Arrows or WASD | D-pad |
| Z / X / C / V | A / B / X / Y |
| Enter | Plus |
| Space | Minus |
| F5 / F9 | Save / load host state |

Snake uses directions to start, Minus to pause, and Plus to quit. Its original
game has no sound, native save feature, or restart menu. Close and relaunch after
a collision. Host save states are an added runtime feature, bound to this build;
they are not Switch account saves. Saving while guest files are open or audio
is actively playing is explicitly unsupported.

`--data-dir PATH` selects the local data directory. The default is
`porttool-data` under the launch directory. Guest `sdmc:/` paths are confined
beneath it; absolute paths, traversal, symlink/reparse-point components and drive
paths are rejected. Do not export this directory or generated port sources in
Site packets. Existing exchange attachment restrictions remain in force.

For development, `--frames N --fast --input script.txt --trace trace.jsonl`
provides a deterministic HID test run. Each input line is `tick hexadecimal-mask`;
the mask remains held until the next line. This uses the same pad state as native
keyboard input. Linux `build-switch --target headless` is a development check,
not a Windows gameplay result.

## Reproducing the Windows proof

`scripts/verify_switch_homebrew.py` pins a public MIT homebrew source commit,
builds its unchanged source as an actual AArch64/libnx ELF and NRO with Clang,
recovers that NRO, builds the generated C for Windows, and tests gameplay.
It never builds the original game source for the Windows host.

```powershell
python scripts/verify_switch_homebrew.py --target windows --scratch C:\Local\switch-proof --receipt C:\Local\windows-proof.json
```

The first recipe is
[samjones246/snake-nx](https://github.com/samjones246/snake-nx), commit
`f417ed0311a2563025acd66ed05bf1053ec91c92` (MIT). The toolchain recipe uses
devkitPro target libraries from the SHA-256-pinned public image layer in
`scripts/switch_sdk.py`. The script verifies that digest. `pack_nro` packages
the linked Switch ELF in the standard asset-free NRO0 layout; ordinary local
inputs can also use the SDK's `elf2nro` output.

The checks cover movement, eating, growth, the game's own score rendering,
pause/resume, wall collision, a save-state round trip, Win32 presentation, and
native keyboard messages. No audio calls occur in the first title; it cannot
validate game audio. A metadata receipt lists the exact checks and their results.

The isolated **Switch homebrew Windows proof** workflow keeps all game files in
the runner's temporary directory, uploads only the small JSON verification
receipt, and removes temporary files afterward. It does not publish games,
generated game C, screenshots, NROs, ELFs, assets, saves, or game executables.
It does not change the Mario 64 or PlayChoice-10 adapters.

Web testing and the second unrelated title follow the first Windows gameplay
proof. Until both titles work, this is a scoped experimental backend, not a
general Switch compatibility claim.

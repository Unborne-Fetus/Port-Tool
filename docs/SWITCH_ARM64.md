# Experimental Switch homebrew ports

This backend translates reachable integer ARM64 functions from a **local NRO/NSO
and its matching, unstripped ELF** into editable C. The executable contains the
recovered image and does not need the NRO at runtime. There is no opcode decoder,
console CPU interpreter, JIT, or dynamic CPU fallback in the output.

The runtime replaces a documented subset of the libnx ABI. It starts at `main`
after running application constructors; it does not run Horizon's boot/service
initialization. It supplies a linear RGBA8888 surface through Win32 GDI or browser
Canvas, one keyboard-backed pad, a bounded guest heap, confined local file IO,
host save states, and signed 16-bit stereo 48 kHz PCM through WinMM or WebAudio.
It statically lowers integer instructions, scalar floating point for ordinary
finite values, and vector transfers/lane moves/basic bitwise operations. Full
NEON arithmetic, FPCR/FPSR behavior, NaN payload fidelity, NVN, deko3d, threads,
accounts, networking and a general retail runtime are outside this scope.
Read-only RomFS and selected NSP/XCI import are covered in
[Switch package recovery](SWITCH_PACKAGES.md). Encrypted inputs use an explicitly
configured local extractor and local keys.

## Verified capability matrix

| Input | Windows | Browser | Saving | Sound |
| --- | --- | --- | --- | --- |
| MIT `samjones246/snake-nx` | Gameplay tested in a real Win32 window; keyboard input, movement, food, growth, score, pause/resume and wall collision | Gameplay tested in real Chromium/WASM/Canvas, including keyboard, pointer controls and the normal animation clock; no game-file picker | Added host snapshots; browser IndexedDB survives reload | Original game is silent |
| MIT `BernardoGiordano/2048` | Gameplay tested with moves, merges, score, restart, loaded win/loss states and original save-file reopening | Gameplay tested with moves, merges, score, loss/restart, host snapshots and original game-file persistence | Original 68-byte game save plus optional host snapshots | Original game is silent |
| Original Port Tool PCM probe | Recovered ARM64 produces checked samples and completes the guest buffer-release round trip | Recovered ARM64 submits checked samples to WebAudio and completes the release round trip | Not applicable | Adapter test only; physical listening and real game audio remain unverified |

These are automated gameplay tests, not manual human playtests or a frame-rate
equivalence claim. Two unrelated titles establish reuse of this architecture/ABI
subset. They do not establish general Switch compatibility. The original PCM
probe is explicitly **not** counted as a third game or as gameplay.

The Windows CI runner reported no audio output device. Its PCM sample-integrity
and release checks passed through the WinMM adapter, with zero bytes delivered
to a device. The browser PCM probe delivered 4096 checked bytes to a running
WebAudio endpoint. Neither result is a physical listening test.

Small metadata receipts and their exact CI revision are under
[`verification/switch`](verification/switch). No game code, assets, images,
executables, NROs, ELFs or saves are included there.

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

Builds compile into fresh temporary outputs and verify the expected artifacts
before replacing the previous executable. A compiler that exits successfully
without producing output cannot validate an older binary. Failed compilation
preserves the previous build.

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

Constant function pointers passed to `atexit`/`__cxa_atexit` are recovered by
static address propagation. Application initializers and finalizers execute as
recovered code. The allocator, C++ new/delete and guard operations use the host
ABI; C++ exceptions stop explicitly. GCC unwind registration and libstdc++'s
exception-pool/TLS initializers are omitted because that guest exception runtime
is replaced. Their exact names are recorded in each recovery/proof receipt.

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
they are not Switch account saves. They include a SHA-256 identifier of the port
directory's C/header/generated sources, target and build options; an edited port
must not silently resume an older host snapshot. The original 2048 game file
continues to work across such rebuilds. Saving while guest files are open or audio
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

The PCM subset permits up to eight submitted buffers after audio start. It
supports polling and indefinite waits; finite positive audio wait timeouts and
positive timed `svcSleepThread` delays stop explicitly. Browser waits yield and
resume at the ABI entry without blocking the page. Neither game exercises audio;
the separate PCM probe checks sample integrity and buffer release. An accepted
output endpoint does not mean somebody listened to the sound.

## Browser player

After Windows works, use an activated Emscripten SDK:

```sh
python -m porttool build-switch /local/port --target web --compiler emcc
```

The browser bundle is `index.html`, `player.js`, `build-id.js`, `game.js` and
`game.wasm`. Serve those files from an HTTP origin and press **Start game**.
The player needs no SDK, ROM selection or account setup. Opening an HTML file
with `file://` is not a supported WebAssembly hosting method. The tool does not
automatically publish game bundles to GitHub or the companion Site.

Use the on-page Save/Load buttons for host snapshots. For 2048's original save,
exit normally with Plus/Enter; the player then flushes the game file to IndexedDB.
Browser data is separated by input SHA-256 and origin. Build-specific host states
are checked independently. The C stack has an explicit 2 MiB budget with overflow
checks; guest memory remains a separate bounded 64 MiB region.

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

The second recipe is [BernardoGiordano/2048](https://github.com/BernardoGiordano/2048),
commit `d282ee4e5e77475b33606c7b994ad2629d78c795` (MIT). Select it with
`--title 2048` and a separate scratch directory. Its unchanged C++ source and
embedded fonts produce the Switch input. No original game C++ source is compiled
for the Windows or web host. LLD receives a local copy of the SDK linker script
with explicit TLS metadata; the target image and software-TLS layout are retained.

The checks cover movement, eating, growth, the game's own score rendering,
pause/resume, wall collision, a save-state round trip, Win32 presentation, and
native keyboard messages. No audio calls occur in the first title; it cannot
validate game audio. A metadata receipt lists the exact checks and their results.

The isolated **Switch homebrew Windows then web proof** workflow keeps all game files in
the runner's temporary directory, uploads only the small JSON verification
receipt, and removes temporary files afterward. It does not publish games,
generated game C, screenshots, NROs, ELFs, assets, saves, or game executables.
It does not change the Mario 64 or PlayChoice-10 adapters. The browser job depends
on successful Windows gameplay for both titles. The workflow also runs the
original PCM probe, with `gameplay_tested: false` in its receipt.

For local browser QA, install optional `playwright==1.66.0` and Chromium, then run
`scripts/verify_switch_web.py` with the local port directory, `--title`, a local
`--profile` and `--receipt`. It exercises a controlled frame clock for reproducible
steps and a separate ordinary browser clock check. `scripts/verify_switch_pcm.py`
checks the audio bridge. Neither script uploads game data.

### NSP and XCI intake

Analyze accepts an unpacked NSP (PFS0) or XCI (gamecard HEAD and HFS0
partitions) and inventories its bounded directory. It reports counts and
types only, does not open embedded content or entitlement files, and does not
authenticate packages. No keys, decryption, conversion, execution, or build
are provided for these container types. An NRO-like name inside a catalog
does not establish executable content. For the tested homebrew path, import
a separately supplied unencrypted NRO and its own matching unstripped ELF.

### Standalone NSO0 proof (raw or LZ4)

`inspect-switch` and `recompile-switch` also accept an already available,
unencrypted standalone NSO0 with its exact symbol-bearing
AArch64 ELF. This is a separate local input, not an NSP/XCI extraction path.
The parser keeps independent stored and load ranges. Raw segments and standard
[Switchbrew elf2nso](https://github.com/switchbrew/switch-tools/blob/master/src/elf2nso.c)
LZ4 raw blocks can be mixed. The complete load map and zero-fill BSS fit a
bounded budget, expanded lengths must match exactly, and all advertised
segment SHA-256 hashes are verified over the expanded bytes. The RX/R/RW bytes
and BSS size must also match ELF PT_LOAD headers exactly.
The same ahead-of-time C emitter and restricted local host ABI are used. An
authored test module, packaged both raw and LZ4-compressed, renders a resting
green pixel then a red pixel on input through the built headless binary; it does not test or support retail gameplay.

```sh
python -m porttool inspect-switch /local/fixture.nso --symbols /local/fixture.elf
python -m porttool recompile-switch /local/fixture.nso --symbols /local/fixture.elf --output /local/recovered
python -m porttool build-switch /local/recovered --target headless
```

This path does not open encrypted packages, accept other compression formats,
resolve dynamically linked modules, provide TLS, or implement Horizon services
or a retail graphics path. It remains subject to the matching ELF, static
instruction, and host ABI requirements above.

# Port Tool

[Windows downloads](https://github.com/Unborne-Fetus/Port-Tool/releases) · [Chat handoff companion](https://port-tool.r4f86c2gzg.chatgpt.site)

Port Tool is a local reverse-engineering and porting workbench for unfamiliar
games. It selects formats and CPU backends rather than looking up game titles.
The local tool handles analysis, source recovery and builds. The companion Site
turns **one issue** into a prompt and a small set of files for a fresh regular
ChatGPT chat, Codex, or Code Bot. Automatic chat control is not required.

The experimental [Switch ARM64 backend](docs/SWITCH_ARM64.md) now has Windows
and browser gameplay proofs for two unrelated MIT homebrews: `snake-nx` and
`2048`. It translates a local NRO plus matching ELF into editable C and supplies
a limited libnx runtime for graphics, input, local saves and PCM audio. The game
players need no runtime ROM selection. See the linked capability matrix for
exact behavior and limits; these results cover a 2D homebrew subset, not general
retail Switch compatibility. All game files stay local, and existing backends
remain available.

## Start on Windows

Download the portable ZIP, extract the entire folder, and open **PortTool.exe**.
It opens a workbench in your browser and runs on your own computer. Python,
Capstone, DolRecomp, and N64Recomp are bundled. No OpenAI API key is needed.

Choose a game file, review its code map and blockers, then recover source or
configure a runtime project. Native compilation requires CMake and a C/C++
toolchain. Web compilation additionally requires an installed, activated
Emscripten SDK. Their executable paths can be set under **Local tools and runtime
settings**. Analysis and source recovery do not need those build SDKs.

The browser UI copies its selected input into the local workspace. The CLI can
analyze an existing file in place. The default workspace is
`%LOCALAPPDATA%/PortTool/projects` on Windows. Nothing automatically uploads the
input, extracted strings, saves, environment, settings, or logs.

## Supported work today

[Switch package recovery](docs/SWITCH_PACKAGES.md) connects supported NSP/XCI
programs to static ARM64 recovery with a matching ELF and read-only RomFS.
Use `porttool port-switch` for the combined build. Retail Switch runtime
compatibility remains incomplete. Keys and game content stay local.

| Work | Support |
| --- | --- |
| Header/load-map analysis | N64 z64/v64/n64, DOL, GameCube disc, Genesis 68000, GBA ARM7TDMI, SNES reset candidates, ELF32/64, PE32/64 |
| Instruction sampling | MIPS, PowerPC, 68000, x86/x64, ARM, AArch64, RISC-V through Capstone |
| Outer containers | ZIP inventory and safe member extraction; optional 7-Zip inventory and single-file extraction; RVZ identification |
| Editable C recovery | DOL/GameCube disc through DolRecomp; N64 ROM with reviewed function TOML or suitable symbol-bearing MIPS ELF through N64Recomp |
| Compilation | Recovered PowerPC CPU static library; attached native/web CMake runtime projects |
| Assets | File-table extraction from uncompressed GameCube discs |
| Chat handoff | Build status, one known issue, local file path references, exact repro and test steps |

This is an early workbench, not an automatic compatibility guarantee. A new game
can still need work on executable coverage, overlays, compression, graphics,
audio, input, timing and storage. CPU source recovery is distinct from a playable
port. Unsupported recovery stops explicitly; this tool supplies no CPU
interpreter or dynamic CPU fallback. PE host architecture does not establish the
architecture of a retro game embedded inside that executable.

## Retro expansion

The [console inventory through 2013](docs/CONSOLES_2013.md) adds format inspection
for 3DS, Vita, Wii U and PS4. Their playable runtimes remain unimplemented.

[Major consoles through 2006](docs/PRE2007_CONSOLES.md) now have an explicit
coverage report. Experimental Atari 2600/5200/7800 and BIOS-free ColecoVision
players use `porttool port-console`. The report identifies the fifteen newly
requested entries that still have no player. `porttool console-status` exposes
the same unfinished scope locally.

The local home screen and `porttool capabilities` list the expansion
platforms, with separate identification, analysis, and experimental proof
stages. No platform-level row promises playable retail games. Only a
title-specific test receipt can establish actual gameplay for a given build.

- `porttool build-sega8`: strict static Master System and Game Gear builds for
  reviewed unbanked cartridges. Authored demo ROMs verified input, video, and audio.
  See the [Sega 8-bit build notes](porttool/templates/sega8/README.md).
- `porttool port-gb input.gb NEW_DIRECTORY --target windows --compiler clang`
  builds a standalone player for supported 32 KiB DMG cartridges. For a single
  HTML player use `--target web --compiler PATH_TO_WASM_CLANG`. See the
  [independent Game Boy replay results and limitations](docs/verification/gb/README.md).
- `porttool build-gb-web input.gb new-output.html --compiler zig`: fixed
  32 KiB GB/GBC background-tile browser player with arrows; no sprites,
  audio, saves or banking. A Wasm-capable Clang can be used in place of Zig.
- `porttool recover-gb-startup input.gb startup.c`: reviewed fixed-cartridge
  SM83 subset. Supply a host for memory and peripherals.
- `porttool build-snes-bootstrap input.sfc new-output-directory`: one-bank
  LoROM browser player with two guest-written sprites, backdrop and keyboard
  input. An authored test title reaches its goal without a CPU interpreter.
- `porttool build-gba-mode3 input.gba new-output.html`: bounded ARM-only startup
  compiled into a self-contained browser Mode 3 player with arrow keys. No
  Thumb, audio, saves or broader PPU behavior is supported by this path.
- `porttool recover-ps1-leaf input.exe leaf.c`: audited, bounded PS1 arithmetic
  leaf, with explicit return and delay-slot validation.
- `porttool recover-ps1-frame input.exe frame.c`: bounded PS1 MMIO frame
  callback for a caller-supplied host, not a full boot environment.
- `porttool inspect-neogeo-program input.zip mapping.json`: exact-hash ZIP
  program mapping. No title-based auto-detection, BIOS, or complete runtime.
- `porttool build-pce-static`: audited local headless HuCard build. It needs
  a pinned, separately installed SDK, reviewed seed map and ROM-read windows;
  see the [strict PC Engine guide](docs/pce-static.md).
- `porttool recover-sh2-leaf`, `porttool recover-ps2-entry`, and
  `porttool recover-psp-entry`: bounded C source proofs for SH-2, R5900 and
  fixed Allegrex inputs. `porttool inspect-dreamcast-elf` optionally emits a
  strict SH-4 integer leaf. None supplies a complete console runtime.
- `porttool diagnose-gba-startup`: bounded ARM startup diagnostics with explicit
  ROM-read grants. Reports the next state boundary without exporting a game.
- `porttool segacd-boot input.cue`: inspect reviewed Sega CD initial data-track
  boot records from a supported CUE or Mode 1 image. Extract IP/SP locally only
  after checking the reported SHA-256. The authored static dual-68000 fixture
  is not a commercial disc boot or a full console runtime. See the
  [Sega CD boot guide](docs/segacd-boot.md).

Game Boy/Color and the standard Sega 8-bit/32X headers are identified by
content. Optical-media probes do not support every multi-track layout.
A separate Sega CD boot reader checks the first data track; Saturn and
Dreamcast header probes alone do not verify disc boot. For PlayStation discs the tool
reads a bounded ISO9660 boot layout (cooked or raw data sectors), not file
extensions. Compressed, encrypted, malformed, or unsupported images still
require an explicit validated loader. Input data stays local.

## One end-to-end, two-way exchange

1. Analyze and build locally. Failed actions and compiled artifact hashes appear
   in the project report. A compiled CPU library remains labeled as a CPU library.
2. Choose **Prepare handoff**. Review one actual issue, its observed and expected
   behavior, relevant paths, exact repro steps and exact tests. Optionally add a
   message and explicitly select up to eight small UTF-8 source or patch files.
3. Export `exchange.porttool.json`. The packet contains the metadata, messages,
   and text files you selected. ROMs, saves, credentials, unselected files, local
   settings, sampled ROM text and complete logs are excluded. Selected text files
   are checked for unsupported types, binary data and common credential patterns.
4. Import it into the existing [private companion Site](https://port-tool.r4f86c2gzg.chatgpt.site).
   It processes the packet in your browser. The chat bundle contains five core
   files: `START_HERE.md`, `BUILD_STATUS.json`, `KNOWN_ISSUE.md`,
   `REPRO_AND_TESTS.md`, and `FILE_PATHS.json`. Selected messages and source files
   are included separately when present.
5. Copy the prompt or download the ZIP for a fresh regular chat or coding agent.
   Code Bot handles the ChatGPT-side workflow. No automatic chat control is needed.
6. In the Site's **Send a reply for review** panel, paste a message and select the
   response files or proposed patches. Download `return.porttool.json`.
7. In the local **Review inbox**, import that return packet. Its project ID,
   source checksum, file checksums and review-only policy are checked. Files go
   into a separate local inbox. **No patch is applied and no returned file is
   executed.** Download individual files for review using **Download for review**.

The exchange is explicit and file-based in both directions. The Site has no
upload API, database, chat automation or API-key setup. It reads chosen packets
in the browser and creates downloads. ROMs, saves and credentials stay local.
Each selected text file is limited to 256 KiB; total selected contents are
limited to 2 MiB. Review the selection and message text before sharing.
`handoff.porttool.json` remains supported for metadata-only exports.

## CLI and development

```sh
python -m pip install -e .
python -m porttool analyze /path/to/game.dol
python -m porttool list
python -m porttool recover PROJECT_ID
python -m porttool build PROJECT_ID --target cpu
python -m porttool handoff PROJECT_ID --output handoff.porttool.json
python -m porttool exchange-export PROJECT_ID --message "Review this issue" --file src/runtime.c --output exchange.porttool.json
python -m porttool review-import PROJECT_ID return.porttool.json
python -m porttool reviews PROJECT_ID
python -m porttool serve
```

Global `--workspace /path/to/workspace` goes before the subcommand. Configure
tool/runtime paths with `configure PROJECT_ID config.json`. The portable EXE
accepts the same subcommands. A native/web CMake runtime configuration is:

```json
{
  "tools": {"cmake": "C:/Tools/CMake/bin/cmake.exe"},
  "runtime": {
    "source_dir": "C:/Projects/MyPort",
    "native_target": "MyGame",
    "native_artifacts": ["Release/MyGame.exe"],
    "web_target": "MyGame",
    "web_artifacts": ["MyGame.js", "MyGame.wasm"]
  }
}
```

Artifacts use forward-slash paths relative to that build's output directory.
An output must exist before it is recorded as compiled. Game data must be packed
by the runtime project when making a self-contained game distribution.

Build architecture compilers with `python scripts/build_toolchains.py`. Pins are
in `toolchains.lock.json`. No game-specific patches or function addresses are
embedded in these backends. New architecture backends belong in the format,
analysis and operation layers rather than a game-name whitelist.

Run `python -m unittest discover -s tests -v`. Real compiler integration checks
use `PORTTOOL_DOLRECOMP`, `PORTTOOL_N64RECOMP`, and
`PORTTOOL_TEST_ARTIFACTS=test-results`; then run
`node --test tests/site-handoff.test.mjs`. The integration suite independently
recovers and executes two PowerPC test programs, recovers MIPS C, reproduces the
missing-runtime build error, and passes that handoff through the Site's generator
and an independent ZIP reader. The Site creates a return message/patch packet
which the Python importer validates into a review-only inbox without running a
subprocess or modifying the source. Windows CI also exercises the actual frozen
app, selected-file export, review import and patch download in Edge. Tests use original synthetic programs, not ROMs
or saves from commercial games.

All work stays on `main`. The Site source is under `site/`; its existing project
ID is preserved. `scripts/stage_site.py` copies only its static HTML/CSS/JS.

### Optional GameCube static CPU support

Set `runtime.powerpc_support` to an explicitly trusted source directory with
`cpu/cpu.c`, `cpu/cpu.h`, and `common/types.h`. Its header must expose the
GameCube SPR and cache helpers. On recovery, Port Tool stages those source
files, lowers the known fixed instructions into C and records their original
words, addresses and cycle costs. Unrecognized instructions remain visible
in the fallback audit. The normal **Build CPU** operation compiles with the
selected support; it does not supply video, audio, input, or a playable host.

### Build a trusted runtime with fresh recovery

Attach a local source template through `runtime.source_dir` and set
`runtime.recovery_overlay` to its generated-source subdirectory (for example
`native/recompiled`). Port Tool will build a disposable copy containing the
freshly recovered source files, not the template's old generated files.
Unresolved fallback sites or manifest mismatches stop staging. The original
runtime checkout is untouched. A standalone staging command is also available
for runtimes that need their own toolchain or launch scripts:

```sh
python -m porttool stage-runtime PROJECT_ID /path/to/new-runtime-workspace
```

If the input was moved, import it again from the new location. An identical SHA-256
relinks the existing project and keeps its local settings and build history.
Different input bytes always get a separate project.

Only attach build code you trust. Staging neither compiles nor runs it; the
output remains local, and a staged or compiled runtime is not gameplay proof.

For N64 cartridge recovery, a reviewed per-image exception list can be set
as `runtime.n64_reviewed_exclusions`: an object containing `source_sha256`
and a `symbols` map from reviewed function name to reason. The list must match
the cartridge digest and selected function map. Port Tool reports these
functions as untranslated and retains an explicit runtime verification
blocker; it never creates an empty implementation or claims gameplay from
their exclusion.

Set `runtime.n64_functions_per_file` to 1 when your runtime expects one
C file per function rather than the default batches of 50.

If a trusted native host uses a reviewed generated-source adaptation, set
`runtime.recovery_adapter` in the local project configuration. The adapter
requires the exact input `source_sha256`. An optional `c_include` rule names
two local headers (`after` and `add`) and inserts the second after exactly one
occurrence of the first in each generated C file. Explicit
`replacements` map relative generated paths to `recovered_sha256` and
`reviewed_sha256`: the staged file may use a source from the template at that
same path only when both reviewed byte hashes match. The staging receipt
records the resulting hashes. This is not a patch importer, does not execute
anything during staging, and does not change the review-only inbox.

A CMake template can opt into its own platform features using
`runtime.native_options` and `runtime.web_options`. Set project switches to JSON
booleans, for example `"web_options": {"BUILD_WEB_PLAYER": true}`. Toolchain
settings and arbitrary command-line arguments are not accepted in these maps.

For a reproducible local runtime stage, keep authored sources outside the
root output directories `build/`, `_build/` and `dist/`. Staging skips
these previous builds, dependency caches and CMake state while preserving
ordinary nested source folders. It never alters the template.


### Recheck previously built files

In the local app, open **Build** and choose **Verify build files** on a build.
From the command line, run `python -m porttool verify-build PROJECT_ID` to check the latest local build
against its recorded artifact sizes and SHA-256 digests. Pass `--build-id ID`
to check an older build. The check catches missing or changed output after a
move or interrupted session, does not run any executable, and does not mark
a game as gameplay-tested.

### Local Z80 arcade chip maps

Use `python -m porttool assemble-z80 set.zip reviewed-layout.json new-output-dir`
to verify a known set of locally owned program chips and map their bytes into
separate CPU address spaces. This reads only the exact members named in the
layout. The layout's schema is `porttool.arcade-z80-layout/1`, and its `chips`
array contains objects with `cpu`, `member`, `address`, `size`, and either a full
lowercase `sha256` or both catalog `sha1` and `crc32`. The receipt always records
SHA-256 for each verified local chip. The address and size are integer byte values; ranges
can't overlap within one CPU. Bank-switched layouts are not supported.

The output is private binary input for future recovery, plus a receipt of what
was mapped. It does not disassemble, compile, run or identify a game by name.
Use a reviewed layout with independently verified hashes, not hashes generated
from an unknown ZIP. The chip data is not a Site attachment.

After assembly, run `python -m porttool inspect-z80 new-output-dir maincpu
--entry 0x0000` for a static control-flow report. Provide additional
`--entry` values only for reviewed entry points. The report follows direct
branches, calls and restarts, and lists unresolved control transfers,
conflicts, unmapped bytes, and unsupported instruction forms. It emits neither
game bytes nor CPU code and cannot establish complete coverage. Opcode
lengths and direct branch behavior are based on the
[ZiLOG Z80 CPU User Manual](https://www.zilog.com/docs/z80/UM0080.pdf).

For a reviewed target that uses IX/IY half-register instructions, opt into
their instruction boundaries with `inspect-z80 --index-halves`. These forms
remain outside the default documented subset; arbitrary ignored prefixes
remain unresolved. The length checks were cross-checked against the
[MAME Z80 opcode table](https://github.com/mamedev/mame/blob/master/src/devices/cpu/z80/z80.lst).

`emit-z80-startup` is an experimental, intentionally incomplete C emitter for
a reviewed Z80 reset-code subset (basic loads, memory transfers, flag logic,
and direct branches). It writes new local C source, with one compiled case
per supported address and a bounded instruction budget. Bytes at unsupported
addresses are not executed. The caller supplies data-bus read/write callbacks;
the emitted code does not emulate board hardware or schedule interrupts.
Its assembly receipt and diagnostics do not establish game compatibility.
The C output can contain literals derived from the selected input; keep it local.

PowerPC recovery defaults to 512 guest instructions per C partition when
a DOL contains at least 1 MiB of executable sections, and 4096 for smaller
inputs. If your host compiler still runs out of memory, set
`runtime.powerpc_chunk_instructions` explicitly (128–4096), then recover
again. The receipt records the setting and whether it was automatic.
The partition changes compilation units, not guest addresses, the selected
CPU, or floating-point semantics.

The startup C ABI also exposes an explicit interrupt entry point for a host
that already schedules a board. It supports the CPU-level NMI and IM 1
entry paths, EI delay, and return-from-interrupt state. It does not schedule a
board, implement daisy-chain acknowledgement, or handle IM 0 or IM 2. Recognized instructions update the
seven-bit refresh count per opcode/prefix fetch and accepted interrupt while
preserving its stored high bit. Board hosts must account for any idle HALT
fetches with `porttool_z80_m1`. `LD A,R` reports IFF2 at the instruction
boundary; cycle-level interrupt races are outside this static model.

Use `--word-table address:count` only after identifying a table of
little-endian ROM target addresses. Both Z80 commands validate the table
and every target against mapped chips, then record the reviewed data as
additional analysis roots. They do not guess tables or add a runtime fallback.
A reviewed HALT instruction that actually resumes on a hardware interrupt can
be listed with `--halt-resume 0xaddress` (or `halt_resumes` in a board CPU recipe).
The instruction and its continuation must be mapped and the HALT must lie on
a reached instruction boundary. Execution still waits for a real interrupt.

To emit several verified CPUs for a single local board in one command, use
`python -m porttool emit-z80-board maps local-board.json new-c-directory`.
Use `{"schema":"porttool.arcade-z80-board/1","cpus":[...]}`. Each CPU lists
`cpu`, `image_sha256` from the reviewed mapping receipt, `entries` as
16-bit integer addresses, `index_halves` as a boolean, and `word_tables`
as `[[address,count],...]` (or `[]`). The output contains one namespaced
C translation unit per CPU with bounded 256-byte dispatch pages, the shared
`z80-board.h` host ABI, and a
deterministic receipt of input hashes, generated hashes and unsupported
addresses. The host adapter must still supply memory, peripherals and
scheduling; C emission alone does not certify a playable build. The
generated units can contain protected input-derived constants. Keep them
and the mapped chip files private and out of Git and Site handoffs.

### Recover reviewed N64 microcode

Some N64 programs dispatch separate RSP tasks for audio. For a known cartridge
revision, configure the trusted local RSPRecomp executable under
tools.RSPRecomp and a source-bound runtime.n64_static plan:

    {
      "source_sha256": "<exact SHA-256 of the selected input>",
      "use_absolute_symbols": true,
      "rsp": [
        {
          "function": "reviewed_audio",
          "text_offset": 4096,
          "text_size": 64,
          "text_address": 67113088,
          "targets": [4224, 4232]
        }
      ]
    }

These are example offsets, not an automatic discovery strategy. Use reviewed
ROM offsets, the actual IMEM code load address, and the reviewed low 13-bit
IMEM offsets for computed jumps. The resulting C++ source is generated from
the same verified canonical cartridge as the CPU C, recorded in the recovery
manifest and staged with it. The trusted runtime still has to wire the
appropriate task dispatch to that function. Generated sources do not by
themselves verify audio or gameplay. No data files or ROM are added to the
handoff.

### Build a reviewed mapper-0 game-chip ZIP

For a supported 32 KiB program + 8 KiB graphics cartridge, the mapper-0
adapter verifies the exact selected ZIP chips against a reviewed profile.
It builds static game code with a separately supplied trusted compiler and
runtime. It does not run a CPU interpreter or recreate PlayChoice cabinet
BIOS, menu, credits, timer, or security hardware.

Prepare a trusted mapper-0 runtime with `porttool-recompiler.mjs`,
`porttool-runtime.wasm`, `porttool-selected.map`,
`porttool-native-routines.txt`, `web/link.js`, `web/cartridge.js`, its
C support sources under `codegen/`, and its upstream license. The profile
schema is `porttool.mapper0-chips/1`: set `cart_sha256` to the concatenated
PRG and CHR digest, list the exact ZIP `chips` with `member`, `role`, `size`,
and `sha256`, and supply reviewed `runtime_sha256` entries for `compiler`,
`runtime`, `map` and `native_routines`. An optional `cabinet` chip is
verified but not used for gameplay. Select the profile object in local
settings as `runtime.mapper0.profile` and its trusted checkout as
`runtime.source_dir`. Never run or configure an untrusted runtime.

Build through the normal **Build** tab or `porttool build PROJECT_ID --target web`.
Both targets require Node.js. Native also requires a C11-compatible compiler
and SDL2 headers and library (local `tools.cc`, `runtime.mapper0.sdl_include`
and `runtime.mapper0.sdl_library`). Windows also needs the matching
`runtime.mapper0.sdl_runtime` path for SDL2.dll. The output is recorded with local hashes.
Serve the web output over private localhost HTTP for testing, not a
public site. It contains original or game-derived data. **Verify build files**
checks integrity only; playtesting is separate.

For source installs, enable 7-Zip member support with `python -m pip install -e ".[archives]"`. Use **Extract and analyze** in the Code tab to import one selected file, or use `porttool analyze archive.7z` to list members or `porttool extract archive.7z "member name" output.rom` to extract one selected file without overwriting an existing file. The portable build can recognize the container without the optional dependency.

SNES analysis reports ambiguous reset-window candidates without inventing a mapper. `porttool normalize-snes-mirrors INPUT OUTPUT` can write a new local copy for proven identical mirrors, with before/after digests. It never selects a mapper or marks gameplay as verified.

For a trusted local GenesisRecomp and reviewed cartridge-specific profile, use `porttool recover-genesis INPUT OUTPUT --compiler PATH --profile PATH --sha256 HASH`. Missing audit markers or unresolved targets leave only a local diagnostic, never buildable partial source. Passing recovers 68000 C only; the audio CPU and host runtime remain separate.

GBA analysis checks the cartridge header and follows a bounded set of direct
ARM and Thumb reset paths. Same-block ROM literals can establish some
mode-switch targets. The report lists unresolved indirect transfers instead
of treating a disassembly sweep as a complete function map.

## DS-era static callback work

Nintendo DS and the ten previously partial Windows/web callback routes are documented in
[DS-era console work](docs/CONSOLE_PORTS.md). They add strict static lowering,
limited graphics/control/audio adapters, and local host snapshots. They do not
establish complete console or arbitrary-game compatibility; PS2/PSP results
are explicitly labeled ABI fixtures. Existing backends remain available.

Use `recompile-homebrew` and `build-homebrew` for these local experimental
players. The dedicated workflow verifies real Windows windows before browser
players and publishes metadata only. Game inputs, embedded builds and saves
stay outside the repository and Site.

### Import and preview an existing source-built browser port

Port Tool can register a **trusted, separately compiled WebAssembly build** for
an analyzed original input without adding a game whitelist or launching an
emulator. This local workflow does not compile a cartridge, the Site does not
receive build files, and artifact checks are not gameplay checks.

In the **desktop app**, analyze your own local input or extract its exact
member from an archive. Open **Build**, choose **Import browser ZIP**, and
select a trusted build package that contains `porttool-web.json` at its root
or inside `player/`. Use **Prepare local preview → Open local preview**.
Each project keeps the same isolated loopback address across launches for
browser saves. The import never executes the build, and downloaded handoff
tasks cannot start a preview.

From a terminal, you can also import an unpacked build folder:

1. Run `porttool analyze path/to/original` and keep the project ID,
   `source.sha256`, and `image.format` from the report.
2. Inside the already built static output directory, create
   `porttool-web.json` using the following layout. Replace the example digests
   with actual lowercase SHA-256 values and list all required local assets.
   The hash identifies the intended source; it does not establish build provenance.
3. Run `porttool import-web-port PROJECT_ID path/to/build`, then
   `porttool verify-build PROJECT_ID`. Unlisted files are not imported.
4. For a build you trust, run
   `porttool preview-web-port PROJECT_ID --build-id BUILD_ID --port 8100`.
   Open the printed loopback URL. Use the same port next time to keep that
   game's browser saves, and assign a different port to each game.

```json
{
  "schema": "porttool.web-port/1",
  "source_sha256": "<original game file SHA-256>",
  "format": "gba-rom",
  "entry": "index.html",
  "files": {
    "index.html": "<asset SHA-256>",
    "game.wasm": "<asset SHA-256>"
  }
}
```

Large DS and DSi-enhanced cartridges can now be identified from plaintext
header metadata. This does not read executable code or supply a retail DS
recompiler/runtime. Existing original-DS homebrew recovery remains separate.

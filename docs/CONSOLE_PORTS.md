# DS-era console work

Scope: preserve Game Boy, Game Boy Color, Game Boy Advance, SNES, Master System
and Game Gear; extend the ten previously partial platforms and add Nintendo DS.
Xbox is excluded. Mario 64 and PlayChoice-10 backends are unchanged.
See also the [12 independent Game Boy cartridge replays](verification/gb/README.md),
which are measured separately from the console fixtures below.


**These systems are not fully supported.** This change adds eleven bounded
static entry/callback/ABI demonstrations. It does not establish that arbitrary
homebrew, commercial games, disc boots, or the complete console hardware work.
PS2 and PSP currently have SDK/firmware ABI integration fixtures, not
independently boot-tested console applications. The same original Pixel Quest
rules were authored for these fixtures; this is not a second-title compatibility
claim. Test binaries are generated only in private scratch.

All guest instruction decoding happens before the C build. Generated code has
only compiled instructions and guarded static continuations. Unsupported
instructions and unreviewed edges reject recovery; unimplemented hardware and
code writes stop execution. There is no console CPU interpreter, JIT, or
dynamic fallback. Existing recovery backends remain available separately.

## What the player tests cover

| Demo | Windows EXE | Browser | Audio tested | State tested |
| --- | --- | --- | --- | --- |
| Game Boy, Game Boy Color | Unchecked | Directional tile changes over HTTP | None | None |
| Game Boy Advance, SNES | Unchecked | Movement and goal over HTTP | None | None |
| Master System, Game Gear | Unchecked | Movement and goal over HTTP | WebAudio PSG | None |
| DS | Movement and touch | Direct file, goal and touch | PCM | Host snapshot |
| Genesis, Sega CD, 32X, PC Engine | Movement | Direct file and goal | PSG | Host snapshot |
| Saturn, Dreamcast, PlayStation, Neo Geo | Movement | Direct file and goal | None | Host snapshot |
| PS2 with pad API substitute | Movement | Direct file and goal | None | Host snapshot |
| PSP with firmware API substitutes | Movement | Direct file and goal | PCM | Host snapshot |

The [gameplay workflow](https://github.com/Unborne-Fetus/Port-Tool/actions/workflows/console-homebrew.yml)
requires exactly 11 Windows and 17 browser results. Open a successful run's
summary for the per-system test type, audio observations and input hashes.
The metadata artifacts include build and output hashes for the eleven new
players. Windows checks the displayed player and movement. Browser checks
also verify the goal color in the new demos. Audio checks require generated
samples on Windows and queued buffers in Chromium. Windows queue submission
depends on the runner's audio device.

## Exact hardware scope

| Platform | New executable route | Graphics / input | Audio in fixture | Still missing |
| --- | --- | --- | --- | --- |
| DS | Checked `.nds` CPU maps; resumable ARM9 and ARM7 entries | Main LCDC bitmap; identity-affine sub BG2 bitmap; KEYINPUT, ARM7 SPI touch ADC and shared RAM | ARM7 channel 0 PCM16 | Thumb, 3D, general 2D, DMA/IRQ timing, firmware, cartridge filesystem and console saves |
| Genesis | Cartridge reset-entry loop, compiled calls and bounded VBlank yield; callback mode also available | Mode 5 plane A/basic sprites; TH digital pad | Three-channel square PSG subset (fixture uses one) | Z80, YM2612, full VDP priority/timing, mappers, console saves |
| Sega CD | Explicit IP/SP load map, two 68000 callbacks and shared 2-Mbit Word RAM | Genesis VDP and pad subset | Main-side PSG | BIOS/disc boot, CDC/CDD streaming, CD-DA, RF5C164, RAM ownership/timing and console saves |
| 32X | Cartridge module map; 68000 callback plus master SH2, idle slave | COMM input exchange; RGB555 line table | Main-side Genesis PSG | Active slave, complete three-CPU scheduling, PWM, other VDP modes and console saves |
| Saturn | Fixed big-endian SH2 ELF callback | NBG0 512×256 direct-color VDP2 bitmap; one SMPC INTBACK digital pad | Silent | Second SH2, VDP1, SCSP, disc/BIOS boot, full SMPC protocol and console saves |
| Dreamcast | Fixed SH4 ELF integer callback | PVR RGB565 linear framebuffer; one Maple condition DMA | Silent | SH4 FP, tiled/3D PowerVR, AICA, GD-ROM, VMU, firmware and console saves |
| PlayStation | PS-X EXE frame callback | GP0 untextured rectangles; digital JOY exchange | Silent | BIOS/disc boot, GPU DMA/textures, GTE, SPU, memory cards and console saves |
| PlayStation 2 | Low-32-bit EE callback and explicit reviewed `padRead` substitute | PACKED A+D GIF sprite DMA into a 320-wide PSMCT32 framebuffer | Silent | General R5900/128-bit lanes, IOP/VU, complete GS, SPU2, SDK/boot and console saves |
| PSP | One fixed Allegrex text segment and reviewed return-stub bindings | Display/control firmware ABI substitutes; 512-stride RGBA8888 framebuffer | One mono PCM16 channel through explicit firmware ABI | PRX/relocations, automatic import resolution, GE/GU, kernel/filesystem and console saves |
| PC Engine | Single unbanked 8 KiB HuCard callback | VDC background tiles, VCE palette, one SEL digital pad | One waveform PSG channel | General banking, full HuC6280, sprites, remaining audio channels, CD and console saves |
| Neo Geo | Hash-bound fixed P-ROM and S-ROM ZIP recipe | Cartridge FIX layer and one digital pad | Silent | BIOS/vector switching, protection/banking, C-ROM sprites/zoom, Z80/YM2610 and console saves |

The fixed callback routes assume the documented entry context instead of
recreating firmware boot. A callback returning successfully is not itself a
gameplay result. The proof must also demonstrate guest-controlled movement,
the guest's goal rule, and displayed pixels. The original six backends keep
their previous scope; their presence does not imply complete console support.

### Branch scheduling

The MIPS and SH compilers lower supported instructions in branch delay slots
ahead of time. A conditional branch samples its decision before the slot runs.
Returns capture the target before the slot changes registers. The PlayStation
demo submits its final GPU command word in a return slot. PS2 and PSP persist
the player position there. The 32X, Saturn and Dreamcast demos calculate the
player address in a call slot. The compiler rejects shared slots, nested
branches, SH PC-relative loads in slots and MIPS loads in slots. Ordinary
MIPS loads still require a following NOP.

## Local builds

The authored Genesis input includes its own reset vector, guest call stack,
game loop and VBlank polling. The host resumes its compiled PC at the bounded
video boundary rather than invoking the game frame function. DS similarly
resumes both compiled entries at BIOS VBlank yields without resetting LR.
Neither result is independent physical-console boot evidence or general timing
accuracy. The remaining bare-metal routes still require callback entry context.

Use Python 3.11+, Port Tool, and a trusted native compiler. Windows builds use
Clang with the Windows SDK; WebAssembly builds use the `clang` inside an
Emscripten installation. The generated Windows EXE uses Windows system APIs.
The generated `index.html` embeds its WASM and opens directly in a browser,
with a Play button and no ROM picker, separate server, or external requests.
These are build requirements for the tool, not setup steps for the resulting
game player.

```sh
python -m porttool recompile-homebrew LOCAL_INPUT NEW_PRIVATE_PORT \
  --sha256 REVIEWED_SHA256 --profile LOCAL_PROFILE.json
python -m porttool build-homebrew NEW_PRIVATE_PORT --target windows --compiler clang
python -m porttool build-homebrew NEW_PRIVATE_PORT --target web --compiler PATH_TO_WASM_CLANG
```

A DS profile starts with `{"platform":"nds"}`. DS entries resume after their
VBlank service yield. Other routes use reviewed frame callbacks and may
specify `callbacks.PROCESSOR.entry` and `callbacks.PROCESSOR.frame` as numeric
addresses. Default callback entries are the validated executable entries.
Genesis also accepts `"execution":"entry"` for a resumable reset-entry program;
this uses its checked cartridge stack vector and the bounded VBlank read gate.
Sega CD also requires explicit IP/SP load mappings. Neo Geo reuses the
`neogeo-p-fixed-v1` program recipe plus a hash-bound `fixed` S-ROM record.
PSP/PS2 substitutes require explicitly reviewed numeric return-stub addresses
and allowlisted service ABI identifiers; they are not automatic import or
SDK implementation discovery. See `tests/portable_fixture.py` for complete,
reproducible profiles and original assembly sources.

Controls: arrows/WASD; Z/X for A/B; Enter for Start; Space for Select; Q/E
for L/R. DS touch uses the lower screen. Windows F5/F9 and web Save/Load
store **build-bound host snapshots**, not console save files. Windows uses a
local `.ptstate` file; web uses IndexedDB. Keep the same file origin/browser
profile to retain browser state. No credentials or chat automation are needed.

Generated `game.c`, EXEs, WASM, HTML, screenshots, raw traces and snapshots
contain local game data. Keep them outside the repository, releases and Site
packets. Embedded-data sources/HTML carry a marker blocked by both exchange
validators. Only explicitly selected handwritten source/patches and small
metadata receipts may be exchanged; returned patches remain review-only.

## Reproduce verification

From the repository root, install the package in editable mode with
`python -m pip install -e . playwright` and install the test browser with
`python -m playwright install chromium`. Run Windows and browser proofs in
separate metadata directories. Use the same browser metadata directory for
the two browser commands below.

```sh
python -m unittest discover -s tests -p test_homebrew.py -v
python scripts/verify_console_homebrew.py --target windows --compiler clang \
  --scratch OUTSIDE_REPO_NEW_PRIVATE_DIRECTORY --receipts METADATA_DIRECTORY
python scripts/verify_console_homebrew.py --target web --compiler PATH_TO_WASM_CLANG \
  --scratch ANOTHER_OUTSIDE_REPO_NEW_PRIVATE_DIRECTORY --receipts WEB_METADATA_DIRECTORY
python scripts/verify_existing_players.py --compiler PATH_TO_WASM_CLANG \
  --scratch THIRD_OUTSIDE_REPO_NEW_PRIVATE_DIRECTORY --receipts WEB_METADATA_DIRECTORY
python scripts/check_console_receipts.py WEB_METADATA_DIRECTORY web
python scripts/check_console_receipts.py METADATA_DIRECTORY windows
```

The Windows proof launches real EXEs, sends window keyboard/touch messages,
reads GDI client pixels, and saves/loads through F5/F9. The browser proof opens
the actual self-contained HTML, sends keyboard/pointer events, checks Canvas
pixels and the goal, reloads IndexedDB state across a page restart, and checks
there were no external requests. PCM generation and host queue submission
are separate from listening to physical audio, which is not claimed.

`.github/workflows/console-homebrew.yml` runs Windows first, then the browser.
It also runs `scripts/verify_existing_players.py` against the six pre-existing
players, checking actual Canvas output and keyboard input rather than only
running their generated code in Node. These older players do not gain Windows
or save support from that browser regression check.

The default new-player proof opens `index.html` directly using `file:`. For a
managed browser that blocks all file URLs, the verifier's optional `--http`
uses a temporary loopback-only server. Such a receipt records
`file_scheme_opened: false`; it is not direct-file evidence. CI retains the
default direct-file test. No browser policy is disabled or modified.

It uploads JSON metadata only and removes private game scratch. Receipts have
separate analyzed/recovered/compiled/launched/gameplay fields, exact scope and
limits, a build identity, and `general_console_compatibility: false`.

Before promoting a platform beyond these narrow demonstrations, port and
gameplay-test a second unrelated real homebrew title, extend the missing
hardware/instruction coverage it exercises, and retain title-specific evidence.
Do not mark a platform fully working from this fixture suite alone.

Hardware references: [GBATEK](https://problemkaputt.de/gbatek.htm),
[libnds](https://github.com/devkitPro/libnds),
[32X register definitions](https://github.com/viciious/d32xr/blob/master/32x.h),
[PSX-SPX](https://psx-spx.consoledev.net/),
[PSP SDK](https://github.com/pspdev/pspsdk),
[PS2 SDK](https://github.com/ps2dev/ps2sdk), and the corresponding CPU manuals.
The lowering/runtime/fixture source added here is original MIT-licensed code.

# Major consoles released through 2006

The requested expansion covers 19 previously missing platform entries from the
agreed major-console list, including handhelds. Xbox remains excluded. Four
entries now have experimental static cartridge players. Six have input-format
validation without a playable runtime. Nine remain unavailable, including the
original Odyssey, whose passive game cards contain no executable program.
**The request to support and gameplay-test every console is unfinished.**

Existing GB/GBC/GBA, SNES, Master System, Game Gear, DS, Genesis, Sega CD, 32X,
Saturn, Dreamcast, PS1, PS2, PSP, PC Engine and Neo Geo backends remain available.
Existing NES/PlayChoice, N64 and GameCube work is preserved. Their earlier
limitations remain in effect. Switch and Site workflows are unchanged.

| Requested platform | Implemented operation | Test coverage and remaining work |
|---|---|---|
| Magnavox Odyssey | Explicit hardware-only classification | No CPU program to recover from its passive cards |
| Atari 2600 | Static fixed 2/4 KiB cartridge player | Original input/goal fixture and four independent 8bitworkshop examples. General banking, precise TIA timing/collisions and full audio remain open |
| Odyssey² | Unavailable | 8048 compiler and video/audio/input runtime required |
| Intellivision | Unavailable | CP1610, STIC, PSG, executive ABI and mapping required |
| Atari 5200 | Reviewed fixed 32 KiB entry and ANTIC E/F bitmap player | Original input/goal fixture. BIOS, NMI/DLI, general ANTIC/GTIA, POKEY sound and banking remain open |
| ColecoVision | BIOS-free fixed cartridge player using existing Z80 compiler | Original input/goal fixture. BIOS/NMI, keypad, expansion hardware and PSG noise remain open |
| Atari 7800 | Fixed NTSC A78 player with direct MARIA 160A objects | Original input/goal fixture. DLI, extended/indirect objects, banking and full audio remain open |
| PC Engine CD / TurboGrafx-CD | Unavailable | CD BIOS, load maps, data/audio streaming and integration with existing HuCard backend required |
| Atari Lynx | LNX container geometry validation | Synthetic header/bounds tests. 65C02 extensions, boot/load maps, Suzy and Mikey required |
| 3DO | ARM ELF load-map validation | Synthetic ELF and invalid-entry tests. Portfolio, MADAM/CLIO and disc/runtime integration required |
| Atari Jaguar | Unavailable | Reviewed cartridge maps, GPU/DSP RISC compilers and TOM/JERRY runtime required |
| Neo Geo CD | Unavailable | CD loader, BIOS/audio and sprites integrated with existing cartridge backend required |
| Virtual Boy | Unavailable | V810 compiler, VIP stereo graphics, VSU and input required |
| Neo Geo Pocket | Unavailable | TLCS-900/H, Z80 scheduling, video/audio/input and BIOS required |
| Neo Geo Pocket Color | Unavailable | TLCS-900/H, Z80 scheduling, colour graphics, audio/input and BIOS required |
| WonderSwan | Footer, checksum and reset far-jump analysis | Synthetic checksum/size tests. V30MZ static compiler, bank maps and runtime required |
| WonderSwan Color | Colour flag, footer, checksum and reset far-jump analysis | Synthetic colour mismatch and checksum tests. V30MZ compiler, bank maps and colour runtime required |
| Wii | Explicit Wii DOL validation and existing PowerPC CPU recovery route | Synthetic DOL bounds/entry tests. libogc/IOS, GX, DSP, controllers and filesystem host required |
| PlayStation 3 | Decrypted PPU ELF64 mapping, including OPD entry/TOC | Synthetic PPU/OPD and malformed ELF tests. PPU/SPU compiler, LV2, RSX, threading, audio/input and filesystem host required |

## Use the implemented cartridge players

Generate or obtain a local fixed cartridge, then inspect it with an explicit
platform. Raw Atari formats cannot reliably identify their own console.

```text
porttool console-status
porttool inspect-console local.a78 --platform atari7800
porttool port-console local.a78 NEW_PRIVATE_DIRECTORY --profile reviewed.json --sha256 REVIEWED_SHA256 --target windows --compiler clang
```

A minimal profile contains `{"platform":"atari7800"}`. Atari 2600 uses
`atari2600`. Atari 5200 requires `{"platform":"atari5200","entry":16384}`
with the actual reviewed entry address. ColecoVision uses
`{"platform":"colecovision"}` and takes its default cartridge entry from
the header. Only BIOS-free reviewed code is eligible for the Coleco route.
Additional Z80 roots can be supplied in `targets`. Atari profiles accept
`targets` for indirect jumps and `shared_bytes` for individually reviewed
immutable overlapping instructions, including the 6502 BIT skip technique.
No title whitelist selects a compiler.

Run `game.exe` from the generated Windows directory. For web, select
`--target web --compiler PATH_TO_WASM_CLANG` and use the resulting single
`index.html`. Windows builds require Windows, Clang and the Windows SDK.
Web builds require wasm32 Clang and wasm-ld. End-user players embed their local
input, so they require no runtime ROM picker. Build tools are required during
port creation. Direct file launch is not verified in this managed browser,
whose policy blocks file URLs. Local browser replays use an intercepted
loopback origin. F5/F9 save/load on Windows. Browser Save/Load uses IndexedDB.

The new static 6502 compiler handles regular NMOS operations and stable combined
operations used by homebrew. Unstable opcodes, unknown destinations, writes to
cartridge code, unsupported hardware and unreviewed instruction overlaps stop.
The player supplies no CPU interpreter. Raster timing, hues, collision timing
and sound are approximate. Atari 5200 sound is not implemented. The Atari
5200/7800 paths omit BIOS boot and interrupts. ColecoVision supports TMS9918
Graphics I/II, text and sprites plus simplified PSG tones. Its host callbacks
are removed from snapshots and rebound locally on restore.

## Repeat the tests

```text
python -m unittest discover -s tests -v
node --test tests/site-handoff.test.mjs tests/site-exchange.test.mjs
python scripts/verify_pre2007.py --target windows --scratch NEW_PRIVATE_DIRECTORY --receipts METADATA_DIRECTORY --compiler clang
python scripts/verify_pre2007.py --target web --scratch ANOTHER_PRIVATE_DIRECTORY --receipts METADATA_DIRECTORY --compiler PATH_TO_WASM_CLANG
```

The dedicated workflow runs Windows before browser verification. Its Windows
step launches actual EXEs, samples GDI pixels, posts keyboard events and tests
file snapshots. Its web step compares 600 frames per original fixture against
native code, exercises browser keyboard events, checks actual Canvas pixels at
four points and restores a snapshot. Only metadata is uploaded. Generated ROMs,
source with embedded game data, executables, screenshots and saves stay in
private scratch and are removed by the verifier.

The independent Atari examples are `controls.a`, `fullgame.a`, `brickgame.a`
and `adventure.a` from [8bitworkshop at the pinned source revision](https://github.com/sehugg/8bitworkshop/tree/954c25b8925ceb266d7aeb14aeae5f909c8ca143/presets/vcs/examples).
Assemble with DASM using `-f3`, the matching `vcs.h`, `macro.h` from
`src/worker/lib/vcs` and `xmacro.h` from `presets/vcs`. The
[local recipes](verification/pre2007/local-recipes.json) contain hashes and
reviewed roots only. Pass one recipe to `scripts/check_cartridge.py` with
`--recipe`. This reuses the deterministic input schedule described in the
[Game Boy replay notes](verification/gb/README.md). The controls example showed
a movable sprite, the brick example a paddle, ball, brick rows and scores,
the adventure example a movable character, and fullgame a trail scene.

[Independent replay receipts](verification/pre2007/independent-replays.json)
and original fixture metadata identify exactly what was checked. Four
independent examples from one repository do not establish general cartridge
compatibility. Native and web share generated logic and can share bugs.
These short tests do not prove hardware accuracy, complete gameplay, audio
quality, or long-session stability. The other newly listed systems have no
independent gameplay result in this change.

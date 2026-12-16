# Independent Game Boy cartridge replays

The static SM83 compiler produced matching Linux x86-64 and Chromium WebAssembly
frame hashes for 600 frames per input. Every replay diverged visually from
an idle run and restored its browser snapshot. The final column counts frames
that differed from idle. It measures visible input response only.

| Local input | Observed during short tests | Changed / 600 |
|---|---|---:|
| [Pong](https://github.com/mdsteele/gb-pong/tree/be8c382fa7cd8a78c472fce7f4d84b047d129a00) | Paddle movement, ball bounce and score display | 508 |
| [Snake](https://github.com/raulpy271/snake-game-gameboy/tree/7ccd91a1638f6625b615574960de04e8921f3c9d) | Turns and fruit relocation | 400 |
| [Rubik 1.3](https://github.com/NotImplementedLife/rubik/releases/tag/1.3) | Splash to cube puzzle | 510 |
| [Break Invaders Out](https://github.com/Kaleidosium/break-invaders-out/tree/e0d0c48a286e9bfab3f8a5e4880c96a4f8e78e1d) | Paddle, ball and formation | 120 |
| 2048gb | Tile merges and increasing score | 476 |
| AIRPLANZ | Play menu to player one placement board | 459 |
| Bit Bang | Number puzzle with operation controls | 460 |
| Game (Boy) of Life | Grid and cursor | 505 |
| GB-Wordyl | On-screen keyboard and letter entry | 373 |
| madpews battlegrounds | Scrolling scene with hearts and points | 349 |
| Max Pirate | Level and pause screen | 240 |
| Rex Run | Running scene and increasing score | 459 |

[Replay receipts](replays.json) identify exact inputs by SHA-256. Pong used
RGBDS 0.5.2, `make rom`, then `rgblink -n pong.sym -o pong.gb out/obj/*.o`
and `rgbfix -v -p 0 pong.gb`. Snake used the committed `build/main.gb`.
Rubik used `rubik_1_3.gb`. Break Invaders Out used its pinned submodules,
RGBDS 0.5.2 and `TZ=UTC SOURCE_DATE_EPOCH=1609459200 make all`.
The final eight rows use the 32 KiB builds from the corresponding receipt
keys under [Homebrew Hub entries](https://github.com/gbdev/database/tree/d345ef2a03a97ede6977c7130e7055e065afa87d/entries).

## Build a local input

Use a new private directory per target. The generated C, executable, Wasm and
HTML contain game data. Keep them and any snapshots outside the repository.
For Windows use a Windows developer shell with Clang and the Windows SDK.
For web use Clang with wasm32 and wasm-ld available.

```text
porttool port-gb local.gb new-win --target windows --compiler clang
porttool port-gb local.gb new-web --target web --compiler clang
```

Run `new-win/game.exe` or open `new-web/index.html`. The Windows CI test
uses an authored synthetic cartridge. The 12 independent replays above cover
Linux and Chromium only.

All cartridges use the same compiler. Entry is at 0x100. Unknown hashes
default to the VBlank vector. [Optional profiles](../../../porttool/templates/portable/gb_profiles.json)
supply reviewed interrupt vectors, indirect targets, copied HRAM code
[source offset, destination, length] and specific overlapping instruction
bytes. Use `--profile` with the inner profile object to override these roots.
Uncompiled destinations and modified HRAM instructions stop execution.

## Repeat a comparison from source

Install the package with `python -m pip install -e . playwright` and run
`python -m playwright install chromium`. Use a fresh output path outside
the checkout.

```text
python scripts/check_cartridge.py local.gb ../private-run --compiler clang --native clang
```

The script compares an idle native run with an active native run. Frames
0–89 are idle. Starting at 90, frames with index modulo 20 from 0 to 10
hold the key selected by floor(index / 20) modulo 6 from Enter, Z, Right,
Left, Up, Down. Chromium loads the generated player on an intercepted local
origin with other requests blocked. The test uses keyboard events and checks
the pixel hash against the active native run on every frame. It checks actual
Canvas pixels at 89, 200, 399 and 599, saves at 399 and loads after 599.
Screenshots remain in the private output directory.

## Limits

Both builds share generated logic, so matching frames can share the same bug.
These ten-second checks establish neither hardware accuracy nor completion,
audio quality, long-session stability, or compatibility with other revisions.
Only fixed 32 KiB DMG-compatible images with supported header and RAM layouts
are eligible. ROM remapping, link play and CGB-only graphics remain unsupported.
LCD and interrupt timing are approximate. Sound covers two simplified pulse
channels. Snapshots are specific to the build. They do not import battery saves.

# Reviewed static Sega 8-bit cartridge subset

Port Tool can rebuild a reviewed 32/48 KiB unbanked cartridge with a valid
Master System/Game Gear header to native SDL2 or an HTTP-served WebAssembly
player. Code is translated ahead of time. A missing code address, write that
would remap a bank, unsupported port, or unsupported display mode stops.
No CPU interpreter, console BIOS, arbitrary commercial-library compatibility,
cycle-accurate VDP, raster IRQs, FM, or save support is included. 60 Hz timing,
basic mode 4 tile/sprite rendering, Game Gear crop and color, active-low
controller and PSG are the tested subset; PSG audio output is mono.

```sh
python -m porttool build-sega8 /local/reviewed.sms /local/new-web-dir \
  --target web --compiler /local/zig --sha256 REVIEWED_SHA256
python -m http.server --bind 127.0.0.1 --directory /local/new-web-dir
```

The command optionally takes `--entry` (repeat for verified interrupt entries;
include the reset entry 0) and `--halt-resume` (repeat for verified reachable
HALT offsets). Native additionally specifies an explicit C11 compiler,
`--sdl-include` and `--sdl-library`. On Windows, supply the matching SDL2
development headers/import library and official `--sdl-runtime SDL2.dll`.
The output contains owner-supplied game data. Keep it private.

The regression fixture is an original Port Tool test cartridge, not a
commercial game. It moves to a visible goal, changes the sprite's color,
and plays a tone while moving. Test the generated web target with
`PORTTOOL_SEGA8_WASM=/local/zig python -m unittest discover -s tests -p test_sega8.py`.

Hardware reference: [MAME Sega driver](https://github.com/mamedev/mame/blob/master/src/mame/sega/sms.cpp)
and [Sega VDP implementation](https://github.com/mamedev/mame/blob/master/src/devices/video/315_5124.cpp).

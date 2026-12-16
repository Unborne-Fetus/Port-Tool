# Static GB/GBC tile-background browser proof

`python -m porttool.sm83web local.gb local.html --zig /path/to/zig` lowers a
ROM-only cartridge with the SM83 startup compiler and links it as a freestanding
Wasm module. Open the HTML locally. The browser host reads direction keys through
GB JOYP, renders pixels from guest tile-data and BG map writes, and uses the
guest BGP register for DMG shades or CGB BG palette RAM (15-bit color) for
color cartridges. The module imports only bus reads and writes. The generated
HTML has no ROM image, guest opcode loop, CPU interpreter, or dynamic fallback.

The deliberately bounded execution model calls the static startup function once
per host animation frame; guest HALT marks frame completion. Guest registers reset
with each call, but RAM and VRAM persist. This is appropriate for the authored
fixture, not an accurate hardware HALT or general compatibility claim.
The host only models unsigned tiles from the 9800h BG map, CGB VRAM banks,
background palette writes, basic tile attributes, a small WRAM region and
direction buttons. No sprites, APU, mapper, saves, scrolling, interrupts,
cycle timing or commercial title validation. Unsupported instructions fail
during compilation, and unsupported bus operations stop visibly at runtime.

For the authored proof, follow the moving tile to the right-side target.
The same fixture logic was verified using real left/right keys in Chromium
for both DMG grayscale and independently written CGB red/green colors.
`PORTTOOL_ZIG=/path/to/zig python -m unittest discover -s tests -p test_sm83web.py`
also exercises the CLI, local Wasm assembly, and guest input/output under Node.
Do not distribute builds containing commercial ROM-derived code without permission.

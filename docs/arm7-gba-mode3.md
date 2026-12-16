# Static ARM7 GBA Mode 3 web subset

`python -m porttool build-gba-mode3 local.gba local.html` validates a GBA cartridge
header, statically lowers direct ARM branches and a bounded set of instructions,
and produces a self-contained HTML player. Open the HTML locally. The host
provides just GBA Mode 3 BG2 framebuffer writes, KEYINPUT reads for the arrow
keys, and a cooperative VBlank yield. There is no ROM image or guest-opcode
dispatcher in the generated player. Address dispatch resumes only lifted code.

`python -m unittest discover -s tests -p test_arm7frame.py` creates an original
synthetic cartridge in a temporary directory, goes through the CLI, and
checks actual generated JS rendering/input state. The sample starts with a
green pixel and a red target; holding Right moves the green pixel to the
target and turns it yellow. The same HTML was also verified in Chromium
using real keyboard events and canvas pixel reads.

This is an ARM-only proof, not general GBA support. It has no Thumb, dynamic
code, general RAM, audio, save data, hardware timing, IRQ, PPU layers, DMA,
or native build target. Unsupported instructions fail at generation time,
and unsupported memory accesses fail visibly during execution. Translation
output contains ROM-derived immediates; keep commercial output private.

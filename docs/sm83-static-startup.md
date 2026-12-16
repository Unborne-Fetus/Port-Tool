# Static Game Boy and Game Boy Color startup subset

Run `python -m porttool.sm83static local.gb startup.c`. The compiler verifies a
ROM-only 32 KiB cartridge header, walks only direct successors from cartridge
entry $0100, and writes native C labels and branches. It rejects unknown
opcodes, header execution, and jumps that overlap an instruction operand.
It never fetches a guest opcode at runtime or falls back to an interpreter.

The generated `porttool_sm83_startup` function accepts a context pointer, read
and write callbacks for an external host, and an instruction budget. It returns
0 on HALT and 1 on budget exhaustion. This subset models the accumulator and
zero flag for the implemented loads, compares, logical operations and jumps.
It intentionally does not model bank switching, timing, interrupts, graphics,
audio, boot ROM state, or complete SM83 semantics. A host must implement any
mapped registers it uses. This is not a playable commercial ROM backend.

Only locally supplied cartridge data are read. Generated C can contain
ROM-derived immediates and should remain private. The native regression uses
self-authored synthetic ROM bytes for both monochrome and color headers and
checks a host-input-dependent write for each possible branch.

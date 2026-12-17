# Major consoles through 2013

The inventory now extends the earlier 2006 cutoff through 2013. Xbox remains
excluded under the existing instruction. Earlier backends retain their previous
support and limitations. This extension adds checked input inspection for four
platforms. **It does not add playable runtimes for these four systems.**

| Platform | Validated inputs | Remaining work |
|---|---|---|
| Nintendo 3DS | Unencrypted homebrew 3DSX headers, segment sizes and relocation patch extents | Apply relocations, ARM11/Thumb recovery, GSP/PICA200, DSP, HID and services |
| PlayStation Vita | Decrypted ARM ELF/Velf load maps, Thumb entry flags and SCE module-entry classification | SCE relocations/imports, Thumb recovery, kernel, GXM, sound/input and storage |
| Nintendo Wii U | Decrypted big-endian ELF32/RPX sections, bounded zlib decompression, address ranges and overlap | RPL linkage, PowerPC recovery integration, Cafe OS, GX2, AX and controllers/storage |
| PlayStation 4 | Decrypted x86-64 ELF/SCE executable load maps, entries and address bounds | SELF/PRX loading, static x86-64 recovery, Orbis, GNM/GNMX, audio/input and storage |

Hardware revisions are grouped with the original console families. Wii U is a
separate entry from Wii. The Switch work is described separately in
[Switch package recovery](SWITCH_PACKAGES.md).

```text
porttool console-status
porttool console-status --through 2006
porttool inspect-console local.3dsx --platform 3ds
porttool inspect-console local.velf --platform vita
porttool inspect-console local.rpx --platform wiiu
porttool inspect-console local.elf --platform ps4
python -m unittest discover -s tests -p test_consoles2013.py -v
```

Inspection reports explicitly leave recovery, compilation, launch and gameplay
false. Vita SCE module metadata is preserved separately from a CPU start address.
3DSX relocation records are validated without claiming relocation was performed.
RPX compressed sections are checked without treating the compressed bytes as
instructions. Synthetic format tests cover malformed extents, decompression
bounds, wrong architecture, overlapping mappings and address overflow. No
independent gameplay was tested for these four platforms.

The [earlier console report](PRE2007_CONSOLES.md) still identifies fifteen
previously requested entries without players. The complete console request
remains unfinished. Registering a platform or validating a file does not establish
that its games can be ported.

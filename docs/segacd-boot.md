# Sega CD initial boot review

This local, bounded route verifies a Sega CD disc’s initial data-track layout
and finds the main-CPU IP and sub-CPU SP records. It does not boot a game.

```sh
python -m porttool segacd-boot /local/owned.cue
python -m porttool segacd-boot /local/owned.cue \
  --sha256 REVIEWED_BOOT_SHA256 --output /local/new_boot_records
```

The first command works with start-at-LBA-zero cooked Mode 1 images, raw
2352-byte Mode 1 sectors, or the conservative subset of CUE sheets that
describe a first `BINARY` Mode 1 track with index 01 at zero. To force a
layout, use `--layout cue|iso2048|raw2352`. A raw data track is checked for
sync, Mode 1, and sequential beginning MSF. The reader bounds the first
data track before later same-file audio indexes and never opens separate
audio files. Nonzero first-track offsets, explicit pregaps, other sector
modes and CHD are not supported here. It checks raw framing, not EDC/ECC.

The SHA-256 covers exactly the first 16 normalized data sectors (32 KiB),
not the entire disc or separate media. Only sector-aligned, nonoverlapping
IP/SP records wholly contained within that review window are supported.
Extraction requires that digest to match and writes only the two records and
their metadata into a new private directory. The declared header fields
are evidence, not asserted CPU load addresses, executable boundaries or a
BIOS substitute. Keep extracted boot bytes local.

The optional native QA fixture uses a separately built, trusted
`M68kStepRecomp` and its matching static step ABI. Set
`PORTTOOL_M68K_STEP` and `PORTTOOL_M68K_RUNTIME` (the runtime directory
containing m68k_step.c) and run
`python -m unittest discover -s tests -p test_segacd.py -v`. Two authored
programs rebuild to native callbacks and exchange a value through a
synthetic mailbox; mutated code stops. This verifies extraction and CPU
execution only, not Sega CD bus timing, BIOS, overlays, CDD/CDC, CD-DA,
graphics, sound or gameplay.

Header reference: [Sega CD technical bulletins](https://segaretro.org/images/2/2e/Sega-CD_Technical_Bulletins.pdf)
and [WLA DX Mega CD boot record directives](https://wla-dx.readthedocs.io/en/latest/asmdiv.html#mcdheader).

"""Conservative identification of retro media; does not start guest code."""
from __future__ import annotations

# Names are scope, not a compatibility list. Only title-specific test receipts
# can prove gameplay, not a general capability row or recognized container.
PLATFORMS = (
    ("gb", "Game Boy", "experimental", "32 KiB DMG cartridge ports with sprites, interrupts, pulse audio and snapshots. No general ROM banking or full audio."),
    ("gbc", "Game Boy Color", "experimental", "Fixed-cartridge browser homebrew verified with guest RGB555 colors; no full CGB runtime."),
    ("gba", "Game Boy Advance", "experimental", "Mode 3 browser homebrew and bounded ARM startup traces. Thumb and full runtime remain open."),
    ("nds", "Nintendo DS", "experimental", "Strict dual-CPU unencrypted homebrew loader and ARM static bitmap player; see per-build gameplay receipts. No general DS compatibility."),
    ("snes", "Super Nintendo", "experimental", "One-bank LoROM browser homebrew verified with guest sprites and controls; no full SNES runtime."),
    ("sms", "Master System", "experimental", "Fixed linear cartridge homebrew verified with controller, Mode 4 graphics and audio; no broad mapper coverage."),
    ("game-gear", "Game Gear", "experimental", "Fixed linear cartridge homebrew verified with controller, Mode 4 graphics and audio; no broad mapper coverage."),
    ("genesis", "Genesis / Mega Drive", "experimental", "68000 callback with VDP tiles/sprites, TH pad and PSG proof; no general game, Z80 or YM2612 coverage."),
    ("sega-cd", "Sega CD / Mega-CD", "experimental", "Mapped IP/SP callbacks, shared Word RAM and Genesis graphics/input/PSG proof; no BIOS/disc streaming."),
    ("sega-32x", "Sega 32X", "experimental", "68000 plus master SH2 callback, COMM input and direct-color line-table proof; slave idle, PWM and general runtime open."),
    ("saturn", "Sega Saturn", "experimental", "Single SH2 callback with VDP2 bitmap and SMPC pad proof; no VDP1, second CPU, SCSP or disc boot."),
    ("dreamcast", "Sega Dreamcast", "experimental", "Integer SH4 callback with PVR RGB565 framebuffer and Maple DMA proof; no 3D, AICA or GD-ROM boot."),
    ("ps1", "PlayStation", "experimental", "PS-X EXE callback with GP0 rectangle and digital-pad gameplay proof; no full GPU, GTE, SPU or disc boot."),
    ("ps2", "PlayStation 2", "experimental", "Low-32-bit EE, GIF sprite DMA and explicit padRead ABI fixture; no general R5900, IOP/VU, SPU2 or boot."),
    ("psp", "PlayStation Portable", "experimental", "Fixed Allegrex callback with explicit display/control/PCM ABI fixtures; no PRX/GE or general firmware runtime."),
    ("pce", "PC Engine / TurboGrafx-16", "experimental", "Unbanked HuC6280 callback with VDC tiles, VCE, pad and one PSG channel; existing pinned SDK route preserved."),
    ("neogeo", "Neo Geo", "experimental", "Hash-bound P/S-ROM callback with FIX layer and pad proof; no BIOS, C-ROM sprites, Z80/YM2610 or banking."),
)


def coverage():
    from .consoles2013 import coverage as additional
    return [dict(id=k, name=name, stage=stage, evidence=evidence, gameplay_verified=False)
            for k, name, stage, evidence in PLATFORMS]+additional()


def probe_cartridge(r, h):
    # Import lazily: formats.probe is this module's caller.
    from .formats import FormatError, Image, Segment
    if (len(h) >= 0x150 and h[0x104:0x10c] == bytes.fromhex("ceed6666cc0d000b")
            and h[0x130:0x134] == bytes.fromhex("bbbb333e")):
        if (-sum(h[0x134:0x14d]) - 25) & 255 != h[0x14d]:
            raise FormatError("Invalid Game Boy header checksum")
        code = h[0x148]
        declared = (0x8000 << code) if code <= 8 else {0x52: 72 << 14, 0x53: 80 << 14, 0x54: 96 << 14}.get(code)
        if declared is None or r.size < declared:
            raise FormatError("Unknown or truncated Game Boy cartridge size")
        color = h[0x143] in (0x80, 0xc0)
        platform = "gbc" if color else "gb"
        notes = ["Only the cartridge entry vector is marked as code. Mapper and runtime support must be verified separately."]
        if r.size != declared:
            notes.append("Dump exceeds header size; review padding or bank layout before recovery.")
        return Image(f"{platform}-rom", "sm83", platform, "little", 0x100,
                     [Segment("Cartridge entry vector", 0x100, 0x100, 4, 4, True, "verified entry location")],
                     metadata={"cartridge_type": h[0x147], "color_flag": h[0x143],
                               "rom_size_declared": declared, "ram_size_code": h[0x149]},
                     warnings=notes)
    if len(h) >= 0x200 and h[0x100:0x110].rstrip(b" \0").upper() in (b"SEGA 32X", b"SEGA MARS"):
        return Image("sega-32x-rom", "m68k+sh2", "sega-32x", "big",
                     warnings=["Hardware header only. Review separate 68000 and SH-2 maps before recovery."])
    for pos in (0x7ff0, 0x3ff0, 0x1ff0):
        if r.size < pos + 16:
            continue
        tag = r.read(pos, 16)
        region = tag[15] >> 4
        if tag[:8] == b"TMR SEGA" and region in (3, 4, 5, 6, 7):
            key = "sms" if region in (3, 4) else "game-gear"
            return Image(f"{key}-rom", "z80", key, "little", 0,
                         [Segment("Cartridge reset byte", 0, 0, 1, 1, True, "verified reset location")],
                         metadata={"header_offset": pos, "region_code": region, "rom_size_code": tag[15] & 15},
                         warnings=["Header match only; mapper, BIOS requirements and static code coverage are not yet established."])
    return None


_SYNC = b"\x00" + b"\xff" * 10 + b"\x00"


def probe_optical(r, h):
    """Check only cooked sectors or unambiguous raw MODE1/MODE2 Form1 sectors."""
    import re
    from .formats import Image

    raw_offset = None
    if h.startswith(_SYNC) and r.size % 2352 == 0:
        if h[15:16] == b"\x01":
            raw_offset = 16
        elif h[15:16] == b"\x02" and h[16:20] == h[20:24] and not h[18] & 0x20:
            raw_offset = 24
    marker_at = raw_offset or 0
    layouts = ((2352, raw_offset),) if raw_offset is not None else ((2048, 0),)
    for sig, fmt, cpu in ((b"SEGADISCSYSTEM  ", "sega-cd", "m68k"),
                           (b"SEGA SEGASATURN ", "saturn", "sh2"),
                           (b"SEGA SEGAKATANA ", "dreamcast", "sh4")):
        if r.size >= layouts[0][0] * 17 and h[marker_at:marker_at+16] == sig:
            return Image(f"{fmt}-disc", cpu, fmt, "unknown",
                         metadata={"boot_header_offset": marker_at, "sector_size": layouts[0][0]},
                         warnings=["Data-track boot header only. Disc boot and game executable layout are not verified."])

    def both32(block, off):
        a = int.from_bytes(block[off:off+4], "little")
        return a if a == int.from_bytes(block[off+4:off+8], "big") else None

    for size, off in layouts:
        if r.size % size or r.size < size * 18:
            continue
        total = r.size // size

        def read_block(i):
            if not 0 <= i < total:
                return None
            if size == 2352:
                head = r.read(i * size, off)
                if not head.startswith(_SYNC) or (off == 16 and head[15] != 1):
                    return None
                if off == 24 and (head[15] != 2 or head[16:20] != head[20:24] or head[18] & 0x20):
                    return None
            return r.read(i * size + off, 2048)

        pvd = read_block(16)
        if not pvd or pvd[:7] != b"\x01CD001\x01" or pvd[128:132] != b"\x00\x08\x08\x00":
            continue

        def records(lba, length):
            if lba is None or not 0 < length <= 256 * 1024 or lba + (length + 2047) // 2048 > total:
                return {}
            entries = {}
            for sector in range((length + 2047) // 2048):
                part = read_block(lba + sector)
                if part is None:
                    return {}
                part = part[:min(2048, length - sector * 2048)]
                p = 0
                while p < len(part) and part[p]:
                    count = part[p]
                    rec = part[p:p+count]
                    if count < 34 or len(rec) != count or 33 + rec[32] > count:
                        return {}
                    name = rec[33:33+rec[32]].upper().split(b";", 1)[0]
                    start, span = both32(rec, 2), both32(rec, 10)
                    if (start is not None and span is not None and start + (span + 2047) // 2048 <= total
                            and rec[26:28] == b"\0\0" and not rec[25] & 0x80):
                        prior = entries.get(name)
                        candidate = (start, span, bool(rec[25] & 2))
                        if prior is not None and prior != candidate:
                            return {}
                        entries[name] = candidate
                    p += count
            return entries

        length = both32(pvd, 166)
        if pvd[156] < 34 or length is None or not pvd[181] & 2:
            continue
        root = records(both32(pvd, 158), length)
        matches = []
        umd = root.get(b"UMD_DATA.BIN")
        psp = root.get(b"PSP_GAME")
        if umd and not umd[2] and umd[1] and psp and psp[2]:
            children = records(*psp[:2])
            if b"PARAM.SFO" in children and not children[b"PARAM.SFO"][2]:
                matches.append(("psp", "mips-allegrex"))
        config = root.get(b"SYSTEM.CNF")
        if config and not config[2] and 0 < config[1] <= 2048:
            payload = read_block(config[0])
            if payload is not None:
                for key, cpu, rule in (("ps2", "mips-r5900", rb"BOOT2[ \t]*=[ \t]*cdrom0:\\"),
                                       ("ps1", "mips-r3000a", rb"BOOT[ \t]*=[ \t]*cdrom:\\")):
                    if re.search(rb"^\s*" + rule, payload[:config[1]], re.I | re.M):
                        matches.append((key, cpu))
        if len(matches) == 1:
            key, cpu = matches[0]
            return Image(f"{key}-disc", cpu, key, "little", metadata={"sector_size": size},
                         warnings=["ISO9660 boot metadata identifies the platform, not a verified executable or working game."])
    return None

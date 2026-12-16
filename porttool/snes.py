"""SNES reset-vector evidence, without guessing a cartridge bus mapper."""
from .formats import Image, Segment

_LAYOUTS = (
    (0x7FC0, "LoROM", (0x20, 0x22, 0x30, 0x32), 0),
    (0xFFC0, "HiROM", (0x21, 0x31), 0x8000),
    (0x407FC0, "ExLoROM", (0x20, 0x22, 0x30, 0x32), 0x400000),
    (0x40FFC0, "ExHiROM", (0x25, 0x35), 0x408000),
)

def probe_snes(reader):
    if not 0x8000 <= reader.size <= 0x1000200 or reader.size % 0x8000 not in (0, 512):
        return None
    prefix = reader.size % 0x8000
    declared, blank = [], []
    for header, layout, modes, bank in _LAYOUTS:
        header += prefix
        if header + 64 > reader.size:
            continue
        raw = reader.read(header, 64)
        reset = int.from_bytes(raw[60:62], "little")
        if not 0x8000 <= reset < 0xFFC0:
            continue
        offset = prefix + bank + reset - 0x8000
        if offset + 3 > header:
            continue
        startup = reader.read(offset, 3)
        if startup[0] in (0x00, 0xFF):
            continue
        candidate = (layout, header, reset, offset, raw)
        complement = int.from_bytes(raw[28:30], "little")
        checksum = int.from_bytes(raw[30:32], "little")
        title = raw[:21].rstrip(b" \x00")
        if raw[21] in modes and complement ^ checksum == 0xFFFF and title and all(32 <= c <= 126 for c in title):
            declared.append(candidate)
        elif layout in ("LoROM", "HiROM") and not any(raw[:32]) and startup == b"\x78\x18\xfb":
            blank.append(candidate)
    inferred = False
    if not declared:
        # Require both canonical reset windows to agree and be byte-identical.
        # Without a populated header, this is a boot candidate, not mapper proof.
        if (len(blank) != 2 or blank[0][2] != blank[1][2] or
                reader.read(prefix, 0x8000) != reader.read(prefix + 0x8000, 0x8000)):
            return None
        declared, inferred = blank, True
    resets = {c[2] for c in declared}
    entry = next(iter(resets)) if len(resets) == 1 else None
    unique = len(declared) == 1
    meta = {"copier_header_bytes": prefix,
            "mapping": declared[0][0] if unique else "undetermined",
            "header_evidence": "mirrored reset windows, blank headers" if inferred else "map mode and checksum complement",
            "reset_candidates": [{"mapping": layout, "header_offset": header, "address": reset,
                                  "file_offset": offset} for layout, header, reset, offset, _ in declared]}
    payload_size = reader.size - prefix
    if inferred and payload_size >= 0x10000 and payload_size % 0x10000 == 0:
        # Record evidence only; repeated bytes can also be intentional banking.
        if all(reader.read(prefix + bank, 0x8000) ==
               reader.read(prefix + bank + 0x8000, 0x8000)
               for bank in range(0, payload_size, 0x10000)):
            meta["duplicated_32k_bank_pairs"] = payload_size // 0x10000
        half = payload_size // 2
        if half >= 0x10000 and half % 0x10000 == 0 and all(
                reader.read(prefix + offset, 0x10000) ==
                reader.read(prefix + offset + half, 0x10000)
                for offset in range(0, half, 0x10000)):
            meta["identical_image_half_bytes"] = half
    if unique:
        meta["title"] = declared[0][4][:21].decode("ascii").strip(" \x00")
    return Image("snes-rom", "65c816", "snes", "little", entry, metadata=meta,
                 warnings=["Only reset-vector candidates are established; CPU modes, ROM banking, graphics, audio and any custom cartridge hardware need review."])

def normalize_proven_mirrors(source, output):
    """Explicit local transform for 4+ MiB dumps mirrored at image and bank levels."""
    from hashlib import sha256
    from pathlib import Path
    from .formats import FormatError

    source, output = Path(source), Path(output)
    with source.open("rb") as stream:
        data = stream.read(0x1000001)
    size = len(data)
    half = size // 2
    if not 0x400000 <= size <= 0x1000000 or size % 0x20000 or data[:half] != data[half:]:
        raise FormatError("Expected two byte-identical bank-aligned image halves")
    # Check the copied bytes independently of any filename or report.
    import io
    class Snapshot:
        def __init__(self):
            self.size = size
            self.stream = io.BytesIO(data)
        def read(self, offset, length):
            self.stream.seek(offset)
            return self.stream.read(length)
    image = probe_snes(Snapshot())
    if (image is None or image.metadata["header_evidence"] != "mirrored reset windows, blank headers"
            or image.metadata.get("duplicated_32k_bank_pairs") != size // 0x10000):
        raise FormatError("Expected a headerless SNES image with identical halves in every bank")
    normalized = b"".join(data[offset:offset+0x8000] for offset in range(0, half, 0x10000))
    created = False
    try:
        with output.open("xb") as stream:
            created = True
            stream.write(normalized)
    except BaseException:
        if created:
            output.unlink(missing_ok=True)
        raise
    return {"source_sha256": sha256(data).hexdigest(), "source_size": size,
            "output_sha256": sha256(normalized).hexdigest(), "output_size": len(normalized),
            "operations": ["discard_identical_image_half", "discard_identical_half_of_each_bank"],
            "mapping": "undetermined", "gameplay_verified": False}

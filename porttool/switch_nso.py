"""Bounded, uncompressed standalone NSO0 load maps (no package access)."""
import hashlib
import struct

HEADER_SIZE = 0x100


def read_nso(data, memory_budget):
    if len(data) < HEADER_SIZE or data[:4] != b"NSO0":
        raise ValueError("Expected a complete standalone NSO0 header")
    version, reserved, flags = struct.unpack_from("<III", data, 4)
    if version or reserved:
        raise ValueError("Unsupported NSO0 version or reserved header field")
    if flags & ~0x38:
        raise ValueError("Compressed or unknown NSO0 flags are not supported")
    if any(data[0x1c:0x20] + data[0x2c:0x30] + data[0x6c:0xa0]):
        raise ValueError("NSO0 optional module metadata or reserved fields are not supported")
    bss, = struct.unpack_from("<I", data, 0x3c)
    segments = []
    previous_mem_end = 0
    previous_file_end = HEADER_SIZE
    for i, name in enumerate(("text", "rodata", "data")):
        off, address, size = struct.unpack_from("<III", data, 0x10 + i * 16)
        stored, = struct.unpack_from("<I", data, 0x60 + 4 * i)
        if (not size or stored != size or off < previous_file_end or off + size > len(data)
                or address % 4096 or (i == 0 and address != 0)
                or address < previous_mem_end or address + size > memory_budget):
            raise ValueError(f"Invalid or overlapping NSO0 {name} load range")
        if any(data[previous_file_end:off]):
            raise ValueError("Unexpected data between NSO0 file segments")
        end = address + size
        digest = hashlib.sha256(data[off:off + size]).digest()
        if flags & (8 << i) and digest != data[0xa0 + i * 32:0xc0 + i * 32]:
            raise ValueError(f"NSO0 {name} SHA-256 mismatch")
        segments.append(dict(name=name, offset=off, address=address, size=size))
        previous_file_end, previous_mem_end = off + size, end
    if previous_file_end != len(data) or previous_mem_end + bss > memory_budget:
        raise ValueError("NSO0 trailer or BSS exceeds the supported load layout")
    return dict(data=data, size=previous_mem_end, bss=bss, segments=segments,
                asset_tail=0, sha256=hashlib.sha256(data).hexdigest(), flags=flags)


def matched_load_image(module, elf):
    loads = sorted(elf.segments, key=lambda s: s["address"])
    if len(loads) != 3 or [s["flags"] for s in loads] != [5, 4, 6]:
        raise ValueError("NSO0 needs a matching ELF with exactly RX, R and RW load segments")
    # Only known local dynamic relocation/initialization metadata is used by
    # the shared recovery engine. Dependencies are not provided by a loader.
    elf.require_standalone()
    image = bytearray(module["size"])
    for i, (region, load) in enumerate(zip(module["segments"], loads)):
        start, size, off = region["address"], region["size"], region["offset"]
        raw = module["data"][off:off + size]
        if (start != load["address"] or raw != load["data"]
                or size + (module["bss"] if i == 2 else 0) != load["size"]):
            raise ValueError(f"ELF load map or bytes do not match NSO0 {region['name']}")
        image[start:start + size] = raw
    return image

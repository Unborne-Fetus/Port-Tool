"""Bounded standalone NSO0 load maps (no package access)."""
import hashlib
import struct

from lz4 import block

HEADER_SIZE = 0x100


def read_nso(data, memory_budget):
    if len(data) < HEADER_SIZE or data[:4] != b"NSO0":
        raise ValueError("Expected a complete standalone NSO0 header")
    version, reserved, flags = struct.unpack_from("<III", data, 4)
    if version or reserved:
        raise ValueError("Unsupported NSO0 version or reserved header field")
    if flags & ~0x3f:
        raise ValueError("Unknown NSO0 flags are not supported")
    # The Switchbrew assembler uses alignment marker 1 for RX/R.
    if (any(struct.unpack_from("<I", data, offset)[0] not in (0, 1) for offset in (0x1c, 0x2c))
            or any(data[0x6c:0x90])):
        raise ValueError("NSO0 optional module metadata or reserved fields are not supported")
    bss, = struct.unpack_from("<I", data, 0x3c)
    segments = []
    previous_mem_end = 0
    previous_file_end = HEADER_SIZE
    for i, name in enumerate(("text", "rodata", "data")):
        off, address, size = struct.unpack_from("<III", data, 0x10 + i * 16)
        stored, = struct.unpack_from("<I", data, 0x60 + 4 * i)
        compressed = bool(flags & (1 << i))
        if not compressed and stored==0:stored=size
        if (not size or not stored or (not compressed and stored != size)
                or (compressed and stored > size + size // 255 + 16)
                or off < previous_file_end or off + stored > len(data)
                or address % 4096 or (i == 0 and address != 0)
                or address < previous_mem_end or address + size > memory_budget):
            raise ValueError(f"Invalid or overlapping NSO0 {name} load range")
        if any(data[previous_file_end:off]):
            raise ValueError("Unexpected data between NSO0 file segments")
        end = address + size
        segments.append(dict(name=name, offset=off, address=address, size=size,
                             stored_size=stored, compressed=compressed))
        previous_file_end, previous_mem_end = off + stored, end
    if previous_file_end != len(data) or previous_mem_end + bss > memory_budget:
        raise ValueError("NSO0 trailer or BSS exceeds the supported load layout")
    tables={}
    for name,offset in (('dynstr',0x90),('dynsym',0x98)):
        relative,size=struct.unpack_from('<II',data,offset)
        if size and (relative+size>segments[1]['size'] or name=='dynsym' and size%24):
            raise ValueError('NSO0 dynamic metadata leaves read-only load bytes')
        tables[name]=dict(offset=relative,size=size)
    # Check the entire bounded load map first, including zero-fill BSS, before
    # handing any attacker-controlled block to the safe raw-block decoder.
    payloads = []
    for i, region in enumerate(segments):
        off, size, name = region["offset"], region["size"], region["name"]
        raw = data[off:off + region["stored_size"]]
        if region["compressed"]:
            try:
                raw = block.decompress(raw, uncompressed_size=size)
            except block.LZ4BlockError as error:
                raise ValueError(f"Invalid NSO0 {name} LZ4 block") from error
        if len(raw) != size:
            raise ValueError(f"NSO0 {name} expanded length does not match its load range")
        if flags & (8 << i) and hashlib.sha256(raw).digest() != data[0xa0 + i * 32:0xc0 + i * 32]:
            raise ValueError(f"NSO0 {name} SHA-256 mismatch")
        payloads.append(raw)
    return dict(payloads=payloads, size=previous_mem_end, bss=bss, segments=segments,
                asset_tail=0, sha256=hashlib.sha256(data).hexdigest(), flags=flags,dynamic_tables=tables)


def matched_load_image(module, elf):
    loads = sorted(elf.segments, key=lambda s: s["address"])
    if len(loads) != 3 or [s["flags"] for s in loads] != [5, 4, 6]:
        raise ValueError("NSO0 needs a matching ELF with exactly RX, R and RW load segments")
    # Only known local dynamic relocation/initialization metadata is used by
    # the shared recovery engine. Dependencies are not provided by a loader.
    elf.require_standalone()
    image = bytearray(module["size"])
    for i, (region, raw, load) in enumerate(zip(module["segments"], module["payloads"], loads)):
        start, size = region["address"], region["size"]
        if (start != load["address"] or raw != load["data"]
                or size + (module["bss"] if i == 2 else 0) != load["size"]):
            raise ValueError(f"ELF load map or bytes do not match NSO0 {region['name']}")
        image[start:start + size] = raw
    return image


def pack_nso(elf_path,output,compressed=True):
    """Package a linked local AArch64 ELF into standard NSO0 load segments."""
    from .switch_arm64 import ELF,MEMORY
    elf=ELF(elf_path);elf.require_standalone()
    loads=sorted(elf.segments,key=lambda value:value['address'])
    if len(loads)!=3 or [load['flags'] for load in loads]!=[5,4,6]:
        raise ValueError('NSO0 packing needs exactly RX, R and RW load segments')
    header=bytearray(256);header[:4]=b'NSO0';flags=0x38|(7 if compressed else 0)
    struct.pack_into('<I',header,12,flags);body=bytearray()
    for i,load in enumerate(loads):
        raw=load['data'];stored=block.compress(raw,store_size=False) if compressed else raw
        struct.pack_into('<III',header,0x10+16*i,256+len(body),load['address'],len(raw))
        struct.pack_into('<I',header,0x60+4*i,len(stored));header[0xa0+32*i:0xc0+32*i]=hashlib.sha256(raw).digest();body.extend(stored)
    struct.pack_into('<I',header,0x3c,loads[2]['size']-len(loads[2]['data']))
    for name,offset in (('.dynstr',0x90),('.dynsym',0x98)):
        section=elf.by_name.get(name)
        if section:
            relative=section[3]-loads[1]['address']
            if relative<0 or relative+section[5]>len(loads[1]['data']):raise ValueError('NSO0 dynamic tables must lie in read-only bytes')
            struct.pack_into('<II',header,offset,relative,section[5])
    data=bytes(header+body);module=read_nso(data,MEMORY//2);matched_load_image(module,elf)
    from pathlib import Path
    Path(output).write_bytes(data)
    return Path(output)

"""Bounded Nintendo DS homebrew cartridge loader (no firmware or encryption)."""
import struct


def crc16(data):
    crc = 0xffff
    for value in data:
        crc ^= value
        for _ in range(8):
            crc = (crc >> 1) ^ (0xa001 if crc & 1 else 0)
    return crc


def load_nds(data):
    if not 0x200 <= len(data) <= 32 * 1024 * 1024:
        raise ValueError("DS homebrew must contain a complete header and be at most 32 MiB")
    if data[0x12] != 0:
        raise ValueError("Only original DS mode is supported; no DSi/encrypted inputs")
    if struct.unpack_from('<H', data, 0x15e)[0] != crc16(data[:0x15e]):
        raise ValueError("Invalid Nintendo DS header CRC16")
    cpus = []
    for name, off in (("arm9", 0x20), ("arm7", 0x30)):
        offset, entry, address, size = struct.unpack_from('<4I', data, off)
        valid_ram = (0x02000000 <= address < address+size <= 0x02400000
                     or name == 'arm7' and 0x037f8000 <= address < address+size <= 0x03810000)
        if (offset < 0x200 or not 4 <= size <= 2 * 1024 * 1024 or offset+size > len(data)
                or not address <= entry <= address+size-4 or (address | entry | size | offset) & 3
                or not valid_ram):
            raise ValueError(f"Invalid {name.upper()} file-backed load mapping or ARM entry")
        if any(max(address, c['address']) < min(address+size,c['address']+c['size'])
               or max(offset,c['offset']) < min(offset+size,c['offset']+c['size']) for c in cpus):
            raise ValueError("Overlapping DS processor load mappings")
        cpus.append(dict(name=name,offset=offset,entry=entry,address=address,size=size,
                         data=bytes(data[offset:offset+size]),architecture='arm'))
    # Homebrew commonly starts ARM9 at file offset 0x4000 too. That location
    # alone is not evidence of encryption. Static recovery still never decrypts
    # a secure area, and unsupported entry instructions reject the build.
    return cpus


def probe_nds(reader, header):
    # No title database or extension requirement. CRC and both CPU maps identify
    # this otherwise signatureless container. Malformed .nds files fail closed.
    likely = reader.path.suffix.lower() == '.nds'
    if len(header) < 0x160:
        if likely: raise ValueError("Truncated DS header")
        return None
    if not likely and struct.unpack_from('<H',header,0x15e)[0] != crc16(header[:0x15e]):
        return None
    cpus = load_nds(reader.read(0,reader.size))
    from .formats import Image, Segment
    return Image('nds-homebrew','arm','nds','little',cpus[0]['entry'],
        [Segment(c['name'].upper(),c['address'],c['offset'],c['size'],c['size'],True,
                 'header load range; code/data boundaries still require static recovery') for c in cpus],
        metadata={'dual_cpu':True,'header_crc16_valid':True},
        warnings=['Unencrypted original DS homebrew only. A recognized cartridge is not a gameplay result.'])

"""The major-console scope through 2013, with checked executable inspection."""
import hashlib
from pathlib import Path
import struct
import zlib

from .pre2007 import PLAYERS,coverage as older_coverage,inspect_console as inspect_older
from .formats import FormatError,Image,Reader,Segment,_elf

NEW_SYSTEMS=(
 ('3ds','Nintendo 3DS',2011,'arm','3DSX relocation, ARM11/Thumb, GSP/PICA200, DSP, HID and service runtime remain unimplemented.'),
 ('vita','PlayStation Vita',2011,'arm','SCE relocations, ARMv7/Thumb, imports/kernel, GXM, audio/input and storage runtime remain unimplemented.'),
 ('wiiu','Nintendo Wii U',2012,'powerpc32','RPL relocations/imports, Cafe OS, GX2, AX audio, controllers and filesystem runtime remain unimplemented.'),
 ('ps4','PlayStation 4',2013,'x86_64','x86-64 static recovery, SELF/PRX loading, Orbis services, GNM/GNMX, audio/input and filesystem runtime remain unimplemented.'),
)


def coverage(through=2013):
    if through not in (2006,2013):raise ValueError('Supported console inventory cutoffs are 2006 and 2013')
    rows=older_coverage()
    if through==2013:
        rows += [dict(id=k,name=name,year=year,architecture=arch,stage='analysis',inspect_available=True,
                      recovery_available=False,player_available=False,gameplay_verified=False,evidence=remaining)
                 for k,name,year,arch,remaining in NEW_SYSTEMS]
    return rows


def read_3dsx(data):
    if len(data)<56 or data[:4]!=b'3DSX':raise FormatError('Expected an unencrypted homebrew 3DSX input')
    header,reloc,version,flags,code,ro,size,bss=struct.unpack_from('<HH6I',data,4)
    if header!=32 or reloc!=8 or version or flags or not code or code%4 or bss>size or code+ro+size>64*1024*1024:
        raise FormatError('Unsupported 3DSX header, version or memory layout')
    counts=struct.unpack_from('<6I',data,32);lengths=(code,ro,size-bss)
    records=sum(counts)
    if records>1000000 or 56+sum(lengths)+4*records!=len(data):raise FormatError('3DSX segment or relocation extents exceed input')
    cursor=56+sum(lengths)
    for i,length in enumerate(lengths):
        for count in counts[2*i:2*i+2]:
            word=0
            for _ in range(count):
                skip,patch=struct.unpack_from('<HH',data,cursor);cursor+=4;word+=skip
                if word+patch>length//4:raise FormatError('3DSX relocation patches outside initialized segment')
                word+=patch
    segments=[];address=0x100000;offset=56
    for i,(name,length) in enumerate(zip(('text','rodata','data'),lengths)):
        segments.append(Segment(name,address,offset,length,size if i==2 else length,i==0,'unrelocated homebrew layout'))
        address=(address+(size if i==2 else length)+4095)&~4095;offset+=length
    return Image('3dsx','arm','3ds','little',None,segments,metadata={'relocation_records':records,'relocations_applied':False},
                 warnings=['CPU startup and service runtime unresolved. File layout validation does not execute this program.'])


def read_rpx(data):
    if len(data)<52 or data[:7]!=b'\x7fELF\x01\x02\x01':raise FormatError('Expected a decrypted big-endian Wii U ELF32/RPX input')
    h=struct.unpack_from('>HHIIIIIHHHHHH',data,16)
    if h[0] not in (2,0xfe01) or h[1]!=20 or h[2]!=1 or h[10]!=40 or not 0<h[11]<=4096 or h[5]<52 or h[5]+40*h[11]>len(data):
        raise FormatError('Invalid Wii U ELF section table or CPU type')
    segments=[];memory=0;compressed=0
    for i in range(h[11]):
        name,kind,flags,address,offset,size,link,info,align,entry=struct.unpack_from('>10I',data,h[5]+40*i)
        if kind==0:continue
        if kind!=8 and offset+size>len(data):raise FormatError('Wii U section exceeds file')
        if not flags&2:continue
        expanded=size
        if flags&0x08000000:
            if kind!=1 or size<4:raise FormatError('Invalid RPX compressed section')
            expanded=struct.unpack_from('>I',data,offset)[0]
            if expanded>64*1024*1024-memory:raise FormatError('RPX expanded section exceeds memory budget')
            decoder=zlib.decompressobj()
            try:decoded=decoder.decompress(data[offset+4:offset+size],expanded+1)
            except zlib.error as error:raise FormatError('Invalid RPX compressed payload') from error
            if len(decoded)!=expanded or not decoder.eof or decoder.unused_data or decoder.unconsumed_tail:
                raise FormatError('RPX compressed section length mismatch')
            compressed+=1
        memory+=expanded
        if memory>64*1024*1024 or address+expanded>2**32 or align and (align&(align-1) or address%align):
            raise FormatError('Invalid Wii U section memory extent or alignment')
        if flags&4 and (address%4 or expanded%4):raise FormatError('Unaligned Wii U executable section')
        segments.append(Segment(f'section{i}',address,offset,0 if kind==8 else size,expanded,bool(flags&4),
                                'zlib-compressed' if flags&0x08000000 else 'explicit section layout'))
    spans=sorted((s.address,s.address+s.memory_size) for s in segments if s.memory_size)
    if any(a[1]>b[0] for a,b in zip(spans,spans[1:])):raise FormatError('Overlapping Wii U section mappings')
    if not any(s.executable and s.memory_size for s in segments):raise FormatError('Wii U input has no executable section')
    entry=h[3] or None
    if entry is not None and not any(s.executable and s.address<=entry<s.address+s.memory_size for s in segments):
        raise FormatError('Wii U entry outside executable sections')
    return Image('wiiu-rpx','powerpc32','wiiu','big',entry,segments,
                 metadata={'compressed_sections':compressed,'rpl_relocations_applied':False},
                 warnings=['RPL linkage, Cafe OS and graphics runtime remain unresolved.'])


def inspect_console(source,platform,profile=None):
    rows={row['id']:row for row in coverage()}
    if platform not in {row[0] for row in NEW_SYSTEMS}:return inspect_older(source,platform,profile)
    source=Path(source)
    if source.stat().st_size>64*1024*1024:raise FormatError('Console inspection exceeds the 64 MiB executable budget')
    if profile is not None and (not isinstance(profile,dict) or set(profile)-{'platform'} or profile.get('platform',platform)!=platform):
        raise FormatError('Unexpected platform inspection profile')
    data=source.read_bytes()
    if platform=='3ds':image=read_3dsx(data)
    elif platform=='wiiu':image=read_rpx(data)
    else:
        if data[:4]!=b'\x7fELF':raise FormatError('Provide a decrypted homebrew ELF; encrypted SELF or distribution packages are not executable maps')
        reader=Reader(source)
        try:image=_elf(reader)
        finally:reader.close()
        expected=('elf32','arm') if platform=='vita' else ('elf64','x86_64')
        types=(2,0xfe00,0xfe04) if platform=='vita' else (2,3,0xfe00,0xfe10)
        if (image.format,image.architecture)!=expected or image.endian!='little' or image.metadata['elf_type'] not in types:
            raise FormatError('Executable class, architecture or type disagrees with console')
        limit=2**(32 if platform=='vita' else 64)
        spans=sorted((s.address,s.address+s.memory_size) for s in image.segments if s.memory_size)
        if not spans or any(end>limit for _,end in spans) or any(a[1]>b[0] for a,b in zip(spans,spans[1:])):
            raise FormatError('Invalid or overlapping console load mappings')
        if platform=='vita' and image.metadata['elf_type']!=2:
            image.metadata['sce_entry_field']=image.entry;image.entry=None
            image.warnings.append('SCE module metadata requires export/import and relocation resolution before finding CPU startup.')
        else:
            entry=image.entry&~1 if platform=='vita' else image.entry
            if not any(s.executable and s.address<=entry<s.address+s.size for s in image.segments):raise FormatError('Console entry is outside file-backed code')
            if platform=='vita':image.metadata['thumb_entry']=bool(image.entry&1)
        image.platform=platform
        image.warnings.append('Platform selected explicitly. The CPU format is shared with other systems.')
    return dict(schema='porttool.console-inspection/1',input_sha256=hashlib.sha256(data).hexdigest(),status='analyzed',
                analyzed=True,recovered=False,compiled=False,launched=False,gameplay_tested=False,image=image.to_dict(),remaining=rows[platform]['evidence'])

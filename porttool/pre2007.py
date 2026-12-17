"""Explicit coverage of the requested major console families through 2006.

A listed platform is a work item. Its availability fields describe implemented
operations and never infer gameplay from recognition or successful compilation.
"""
from pathlib import Path


# Platform ID, display name, release year, CPU, remaining runtime work.
SYSTEMS=(
 ('odyssey','Magnavox Odyssey',1972,None,'Discrete circuitry and passive game cards have no executable CPU program.'),
 ('atari2600','Atari 2600',1977,'mos6502','Banking, unstable NMOS instructions, precise raster/collisions, full TIA audio and independent game verification.'),
 ('odyssey2','Odyssey² / Videopac',1978,'i8048','8048 static compiler, video/audio/input runtime and independently verified homebrew.'),
 ('intellivision','Intellivision',1979,'cp1610','CP1610 static compiler, STIC, PSG, controllers, cartridge mapping and executive ABI.'),
 ('atari5200','Atari 5200',1982,'mos6502','BIOS integration, NMI/DLI, general ANTIC/GTIA, POKEY audio, banking and independent game verification.'),
 ('colecovision','ColecoVision',1982,'z80','BIOS services/NMI, keypad, expansion hardware, noise audio and independent game verification.'),
 ('atari7800','Atari 7800',1986,'mos6502','MARIA extended/indirect modes, DMA/DLI, banking, accurate audio and independent game verification.'),
 ('pce-cd','PC Engine CD / TurboGrafx-CD',1988,'huc6280','CD BIOS, data/audio streaming and a reviewed boot/load map integrated with the existing HuCard compiler.'),
 ('lynx','Atari Lynx',1989,'65c02','65C02 extensions, boot/load map, Suzy sprites/math, Mikey, input and audio.'),
 ('3do','3DO',1993,'arm','ARM60 code coverage, Portfolio ABI, MADAM cels, CLIO audio/input and disc loading.'),
 ('jaguar','Atari Jaguar',1993,'m68k','Reviewed cartridge load map, GPU/DSP RISC compilers, TOM/JERRY, video/audio/input and boot.'),
 ('neo-geo-cd','Neo Geo CD',1994,'m68k','CD loader, CD-DA, BIOS services, sprites and Z80/YM2610 integrated with the existing cartridge compiler.'),
 ('virtual-boy','Virtual Boy',1995,'v810','V810 static compiler, VIP stereo graphics, VSU audio, input and cartridge maps.'),
 ('neo-geo-pocket','Neo Geo Pocket',1998,'tlcs900h','TLCS-900/H static compiler, Z80 scheduling, video, audio, input and BIOS services.'),
 ('neo-geo-pocket-color','Neo Geo Pocket Color',1999,'tlcs900h','TLCS-900/H static compiler, Z80 scheduling, colour graphics, audio, input and BIOS services.'),
 ('wonderswan','WonderSwan',1999,'v30mz','V30MZ static compiler, banking, tile/sprite runtime, input and audio.'),
 ('wonderswan-color','WonderSwan Color',2000,'v30mz','V30MZ static compiler, banking, colour tile/sprite runtime, input and audio.'),
 ('wii','Nintendo Wii',2006,'powerpc32','Wii-specific libogc/IOS, GX, DSP audio, controllers and filesystem runtime with gameplay verification.'),
 ('ps3','PlayStation 3',2006,'powerpc64','PPU and SPU static compilation, LV2 services, RSX, audio, controllers, threading and filesystem runtime.'),
)
PLAYERS={'atari2600','atari5200','atari7800','colecovision'}
INSPECTORS=PLAYERS|{'wii','ps3','3do','wonderswan','wonderswan-color','lynx'}


def coverage():
    return [dict(id=k,name=name,year=year,architecture=arch,
                 stage='experimental' if k in PLAYERS else 'analysis' if k in INSPECTORS else 'unavailable',
                 inspect_available=k in INSPECTORS,recovery_available=k in PLAYERS or k=='wii',
                 player_available=k in PLAYERS,gameplay_verified=False,
                 evidence=('New original cartridge fixtures only. ' if k in PLAYERS else '')+remaining)
            for k,name,year,arch,remaining in SYSTEMS]


def inspect_console(source,platform,profile=None):
    import hashlib
    from .formats import FormatError,Image,Reader,Segment,_dol,_elf
    rows={v['id']:v for v in coverage()}
    if platform not in rows:raise ValueError('Unknown pre-2007 console platform')
    row=rows[platform]
    if not row['inspect_available']:raise ValueError(row['evidence'])
    source=Path(source)
    if source.stat().st_size>32*1024*1024:raise ValueError('Console analysis input exceeds 32 MiB')
    data=source.read_bytes();profile=profile or {}
    if not isinstance(profile,dict) or set(profile)-{'platform','entry','targets','shared_bytes','halt_resumes'}:
        raise ValueError('Unexpected console analysis profile fields')
    if profile.get('platform',platform)!=platform:raise ValueError('Profile platform disagrees with requested platform')
    if platform in ('atari2600','atari5200','atari7800'):
        from .early_atari import cartridge
        raw,base,entry,read=cartridge(data,platform,profile.get('entry'))
        image=Image(platform+'-fixed','mos6502',platform,'little',entry,
                    [Segment('Reviewed fixed cartridge',base,len(data)-len(raw),len(raw),len(raw),True,'explicit platform and checked fixed layout')])
    elif platform=='colecovision':
        from .coleco import cartridge
        entry=cartridge(data,profile.get('entry'))
        image=Image('colecovision-fixed','z80',platform,'little',entry,[Segment('Fixed cartridge',0x8000,0,len(data),len(data),True)])
    elif platform in ('wii','ps3','3do'):
        if platform!='wii' and data[:4]!=b'\x7fELF':raise FormatError('Expected a decrypted, uncompressed homebrew ELF executable')
        reader=Reader(source)
        try:image=_dol(reader) if platform=='wii' else _elf(reader)
        finally:reader.close()
        wanted={'wii':('powerpc32','big'),'ps3':('powerpc64','big'),'3do':('arm','little')}[platform]
        if (image.architecture,image.endian)!=wanted or image.metadata.get('elf_type',2) not in (2,0xfe00,0xfe10):
            raise FormatError('Executable class, architecture, type or byte order disagrees with selected console')
        if not image.segments or any(not s.size and s.executable for s in image.segments):
            raise FormatError('Expected file-backed executable segments')
        spans=sorted((s.address,s.address+s.memory_size) for s in image.segments)
        if any(hi>lo for (_,hi),(lo,_) in zip(spans,spans[1:])):raise FormatError('Overlapping console load segments')
        # PS3 ELFv1 entry can identify a two-word OPD function descriptor.
        entry=image.entry
        if platform=='ps3':
            descriptor=next((s for s in image.segments if not s.executable and s.address<=entry<=s.address+s.size-16),None)
            if descriptor:
                offset=descriptor.offset+entry-descriptor.address
                code=int.from_bytes(data[offset:offset+8],'big')
                image.metadata['entry_descriptor']=entry
                image.metadata['toc']=int.from_bytes(data[offset+8:offset+16],'big')
                image.entry=code
        alignment=4
        if image.entry is None or image.entry%alignment or not any(s.executable and s.address<=image.entry<=s.address+s.size-4 for s in image.segments):
            raise FormatError('Console entry is not aligned file-backed executable code')
        image.platform=platform
        image.warnings.append('The platform is explicitly selected. This executable format also occurs on other systems.')
    elif platform=='lynx':
        if len(data)<64 or data[:4]!=b'LYNX':raise FormatError('Expected a Lynx LNX container')
        bank0=int.from_bytes(data[4:6],'little');bank1=int.from_bytes(data[6:8],'little')
        version=int.from_bytes(data[8:10],'little')
        if version!=1 or bank0 not in (256,512,1024,2048) or bank1 not in (0,256,512,1024,2048) or len(data)!=64+256*(bank0+bank1):
            raise FormatError('Invalid Lynx bank geometry, version or container length')
        image=Image('lynx-lnx','65c02',platform,'little',metadata={'bank0_page_bytes':bank0,'bank1_page_bytes':bank1})
        image.warnings.append('Cartridge geometry only. Boot decryption and CPU load addresses remain unresolved.')
    else:
        sizes={0:128<<10,1:256<<10,2:512<<10,3:1<<20,4:2<<20,5:3<<20,6:4<<20,7:6<<20,8:8<<20,9:16<<20}
        if len(data)<128<<10 or data[-16]!=0xea or sizes.get(data[-6])!=len(data) or data[-9] not in (0,1):
            raise FormatError('Invalid WonderSwan cartridge footer, system type or declared size')
        if (sum(data[:-2])&65535)!=int.from_bytes(data[-2:],'little'):raise FormatError('WonderSwan cartridge checksum mismatch')
        if platform=='wonderswan' and data[-9]==1:raise FormatError('Colour-only cartridge selected for monochrome WonderSwan')
        offset=int.from_bytes(data[-15:-13],'little');segment=int.from_bytes(data[-13:-11],'little')
        image=Image('wonderswan-rom','v30mz',platform,'little',(16*segment+offset)&0xfffff,
                    metadata={'requires_colour':bool(data[-9]),'checksum_valid':True,'banked_cpu_map_unresolved':True})
        image.warnings.append('Footer and checksum only. Banked code mapping and static V30MZ recovery remain unresolved.')
    return dict(schema='porttool.console-inspection/1',input_sha256=hashlib.sha256(data).hexdigest(),
                status='analyzed',analyzed=True,recovered=False,compiled=False,launched=False,gameplay_tested=False,
                image=image.to_dict(),remaining=row['evidence'])

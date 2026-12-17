"""Local static builds for reviewed fixed-map Atari cartridges."""
import hashlib
from pathlib import Path

from .mos6502 import compile_6502


PLATFORMS={'atari2600':13,'atari5200':14,'atari7800':15}


def cartridge(data, platform, entry=None):
    """Return a checked immutable load map without guessing raw-cartridge types."""
    if platform=='atari2600':
        if len(data) not in (2048,4096):
            raise ValueError('Atari 2600 supports fixed 2 or 4 KiB cartridges only')
        raw,base=data,65536-len(data)
        def read(a):
            if a&0x1000:return raw[a&(len(raw)-1)]
            raise ValueError(f'6502 code leaves immutable cartridge at {a:#06x}')
    elif platform=='atari5200':
        if len(data)!=32768:raise ValueError('Atari 5200 requires a reviewed fixed 32 KiB cartridge')
        if entry is None:raise ValueError('Review an Atari 5200 program entry; the console BIOS is not included')
        raw,base=data,0x4000
        def read(a):
            if base<=a<base+len(raw):return raw[a-base]
            raise ValueError(f'6502 code leaves immutable cartridge at {a:#06x}')
    elif platform=='atari7800':
        if (len(data)<128 or data[1:10]!=b'ATARI7800' or data[100:128]!=b'ACTUAL CART DATA STARTS HERE'):
            raise ValueError('Expected an Atari 7800 A78 header')
        size=int.from_bytes(data[49:53],'big')
        if (size not in (16384,32768,49152) or size!=len(data)-128
                or data[53:55]!=b'\0\0' or data[57]!=0):
            raise ValueError('Only fixed-map NTSC Atari 7800 cartridges without expansion hardware are supported')
        raw,base=data[128:],65536-size
        def read(a):
            if base<=a<=65535:return raw[a-base]
            raise ValueError(f'6502 code leaves immutable cartridge at {a:#06x}')
    else:raise ValueError('No Atari cartridge adapter for this platform')
    if entry is None:entry=read(0xfffc)+256*read(0xfffd)
    if type(entry)!=int or not 0<=entry<=65535:raise ValueError('Invalid cartridge entry address')
    read(entry)
    return raw,base,entry,read


def recover_atari(source, output, expected_sha256, profile):
    from .homebrew import TEMPLATES, _stage
    if not isinstance(profile,dict) or set(profile)-{'platform','entry','targets','shared_bytes'}:
        raise ValueError('Expected platform, optional entry and reviewed indirect targets')
    data=Path(source).read_bytes()
    digest=hashlib.sha256(data).hexdigest()
    if digest!=expected_sha256:raise ValueError('Input SHA-256 does not match the reviewed cartridge')
    platform=profile['platform']
    raw,base,entry,read=cartridge(data,platform,profile.get('entry'))
    blocks,report=compile_6502(read,[entry],profile.get('targets',[]),profile.get('shared_bytes',[]))
    report.update(name='mos6502',entry=entry)
    # Approximate NTSC hues, computed once during recovery. No floating-point
    # dependency is needed in the player. These are not calibrated TIA colours.
    import colorsys
    palette=[]
    for hue in range(16):
        for level in range(8):
            r,g,b=colorsys.hsv_to_rgb((hue-1)/15 if hue else 0,0.62 if hue else 0,level/7)
            palette.append(str(0xff000000|(int(b*255)<<16)|(int(g*255)<<8)|int(r*255))+'u')
    runtime=((TEMPLATES/'atari.c').read_text().replace('@BLOCKS@',blocks)
             .replace('@ENTRY@',str(entry)).replace('@COLOURS@',','.join(palette)))
    exports=(TEMPLATES/'exports.c').read_text().replace('@INIT@','initialize();').replace('@STEP@','if(!frame(&machine.cpu[0]))return 0;')
    source=('/* PORTTOOL_PRIVATE_GAME_DATA: embedded local input; do not exchange. */\n'
            +f'#define PLATFORM {PLATFORMS[platform]}\n#define IMAGE_COUNT 1\n#define CART_BASE {base}\n'
            +(TEMPLATES/'core.h').read_text()
            +'static const uint8_t image_0[]={'+','.join(map(str,raw))+'};\n'+runtime+'\n'+exports)
    return _stage(output,digest,source,platform,[report],{},'entry')

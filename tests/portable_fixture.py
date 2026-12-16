"""Original, redistributable assembly sources for bounded gameplay proofs.

These generate local test inputs. No commercial code, game assets, BIOS bytes,
saved data, or SDK downloads are needed. They are not compatibility fixtures
for arbitrary titles and are never selected by a title name in the backend.
"""
import struct
import hashlib
import io
import zipfile
from porttool.nds import crc16


class ARM:
    def __init__(self,base):self.base=base;self.words=[];self.labels={};self.fixups=[];self.literals=[]
    def emit(self,*words):self.words.extend(words)
    def label(self,name):self.labels[name]=self.base+len(self.words)*4
    def branch(self,name,cond=14,link=False):self.fixups.append((len(self.words),name,cond,link));self.emit(0)
    def literal(self,reg,value):self.literals.append((len(self.words),reg,value));self.emit(0)
    def mov(self,reg,value):
        for rotate in range(16):
            n=((value<<(2*rotate))|(value>>(32-2*rotate) if rotate else 0))&0xffffffff
            if n<256:self.emit(0xe3a00000|(reg<<12)|(rotate<<8)|n);return
        self.literal(reg,value)
    def finish(self):
        for index,name,cond,link in self.fixups:
            delta=(self.labels[name]-(self.base+index*4+8))//4
            self.words[index]=(cond<<28)|0x0a000000|(int(link)<<24)|(delta&0xffffff)
        for index,reg,value in self.literals:
            offset=len(self.words)*4-index*4-8
            assert 0<=offset<4096
            self.words[index]=0xe59f0000|(reg<<12)|offset;self.words.append(value)
        return struct.pack('<'+'I'*len(self.words),*self.words)


def ds_game():
    """Dual-CPU DS Pixel Quest: arrows reach a goal; touch paints lower screen.

    ARM9 draws the rectangles and changes the winning color. ARM7 polls the
    touch ADC, exchanges coordinates in main RAM, and plays its own PCM tone.
    Both programs yield through the DS VBlank BIOS service; neither host knows
    the player's position, the goal, or the win rule.
    """
    a=ARM(0x02000000)
    a.literal(0,0x04000000);a.literal(1,0x00020000);a.emit(0xe5801000)
    a.literal(0,0x04000240);a.mov(1,0x80);a.emit(0xe5c01000)
    a.literal(0,0x04001000);a.literal(1,0x00010405);a.emit(0xe5801000)
    a.literal(0,0x0400100c);a.literal(1,0x4084);a.emit(0xe1c010b0)
    a.literal(0,0x04001020);a.mov(1,0x100);a.emit(0xe5801000);a.mov(1,0x01000000);a.emit(0xe5801004);a.mov(1,0);a.emit(0xe5801008,0xe580100c)
    a.literal(0,0x04000304);a.literal(1,0x8203);a.emit(0xe1c010b0)
    a.literal(0,0x04000242);a.mov(1,0x84);a.emit(0xe5c01000)
    a.literal(0,0x06200000+2*(96*256+64));a.literal(1,0x801f);a.branch('draw',link=True)
    a.literal(0,0x06800000+2*(96*256+64));a.mov(1,0x1f);a.branch('draw',link=True)
    a.mov(5,16);a.literal(4,0x06800000+2*(96*256+16));a.literal(6,0x04000130)
    a.label('loop')
    a.emit(0xe1a00004);a.mov(1,0);a.branch('draw',link=True)
    a.emit(0xe1d670b0,0xe3170010);a.branch('left',cond=1)
    a.emit(0xe3550040);a.branch('left',cond=0);a.emit(0xe2855001)
    a.label('left');a.emit(0xe3170020);a.branch('position',cond=1)
    a.emit(0xe3550010);a.branch('position',cond=0);a.emit(0xe2455001)
    a.label('position');a.literal(4,0x06800000+96*512);a.emit(0xe0844085,0xe1a00004)
    a.mov(1,0x3e0);a.emit(0xe3550040);a.branch('color',cond=1);a.mov(1,0x3ff)
    a.label('color');a.branch('draw',link=True)
    # Display the same guest-authored position on the lower bitmap too.
    a.literal(0,0x06200000+96*512);a.emit(0xe0800085);a.literal(1,0x83e0);a.branch('draw',link=True)
    a.literal(8,0x02010000);a.emit(0xe5980000,0xe3500000);a.branch('yield',cond=0)
    a.emit(0xe5980004,0xe5981008,0xe1a00080,0xe1a01481,0xe0800001)
    a.literal(1,0x06200000);a.emit(0xe0800001);a.literal(1,0xffff);a.emit(0xe1c010b0)
    a.label('yield');a.emit(0xef050000);a.branch('loop')
    a.label('draw');a.mov(2,8)
    a.label('row');a.mov(3,8)
    a.label('column');a.emit(0xe1c010b0,0xe2800002,0xe2433001,0xe3530000);a.branch('column',cond=1)
    a.emit(0xe2800f7c,0xe2422001,0xe3520000);a.branch('row',cond=1);a.emit(0xe12fff1e)
    arm9=a.finish()
    b=ARM(0x037f8000)
    b.literal(0,0x04000304);b.mov(1,1);b.emit(0xe1c010b0)
    b.literal(0,0x04000500);b.literal(1,0x807f);b.emit(0xe1c010b0)
    b.literal(0,0x040001c0);b.literal(1,0x8a01);b.emit(0xe1c010b0)
    b.literal(0,0x02020000);b.mov(1,0x2000)
    for i in range(16):b.emit(0xe1c010b0|((i*2&0xf0)<<4)|(i*2&15))
    b.mov(1,0xe000)
    for i in range(16,32):b.emit(0xe1c010b0|((i*2&0xf0)<<4)|(i*2&15))
    b.literal(0,0x04000404);b.literal(1,0x02020000);b.emit(0xe5801000)
    b.literal(1,0xfe00);b.emit(0xe1c010b4);b.mov(1,16);b.emit(0xe5801008)
    b.literal(0,0x04000400);b.literal(1,0xa840007f);b.emit(0xe5801000)
    b.literal(4,0x02010000);b.literal(5,0x04000136);b.literal(6,0x040001c2)
    b.label('loop');b.emit(0xe1d500b0,0xe3100040);b.mov(0,0);b.branch('pen',cond=1);b.mov(0,1)
    b.label('pen');b.emit(0xe5840000)
    for command,offset in ((0xd0,4),(0x90,8)):
        b.mov(0,command);b.emit(0xe5c60000);b.mov(0,0);b.emit(0xe5c60000,0xe5d61000,0xe1a01281,0xe5c60000,0xe5d62000,0xe1a021a2,0xe1811002,0xe1a01221,0xe5841000|offset)
    b.emit(0xef050000);b.branch('loop');arm7=b.finish()
    out=bytearray(0x200)
    out[:12]=b'PIXEL QUEST '
    out[12:16]=b'####'
    struct.pack_into('<4I',out,0x20,0x200,0x02000000,0x02000000,len(arm9))
    off7=0x200+len(arm9)
    struct.pack_into('<4I',out,0x30,off7,0x037f8000,0x037f8000,len(arm7))
    struct.pack_into('<H',out,0x15e,crc16(out[:0x15e]))
    return bytes(out)+arm9+arm7


def ps1_game():
    """PS-X EXE frame callback: original Pixel Quest logic using JOY and GP0."""
    words=[];labels={};fixups=[]
    def emit(*v):words.extend(v)
    def ins(op,rs,rt,imm):emit(op<<26|rs<<21|rt<<16|(imm&65535))
    def const(r,n):ins(15,0,r,n>>16);ins(13,r,r,n&65535)
    def branch(label,rs,rt,op=4):fixups.append((len(words),label,op,rs,rt));emit(0,0)
    const(8,0x1f800000);ins(9,0,9,3);ins(41,8,9,0x104a)
    for i,command in enumerate((1,0x42,0,0,0)):
        ins(9,0,9,command);ins(40,8,9,0x1040);ins(36,8,10 if i==3 else 9,0x1040);emit(0)
    ins(41,8,0,0x104a);const(12,0x80040000);ins(35,12,5,0);emit(0);branch('initialized',5,0,5);ins(9,0,5,16)
    labels['initialized']=len(words);ins(12,10,11,0x20);branch('left',11,0,5)
    ins(9,0,11,64);branch('left',5,11);ins(9,5,5,1)
    labels['left']=len(words);ins(12,10,11,0x80);branch('position',11,0,5)
    ins(9,0,11,16);branch('position',5,11);ins(9,5,5,-1)
    labels['position']=len(words);ins(43,12,5,0)
    def rectangle(color,point,size):
        const(11,0x60000000|color);ins(43,8,11,0x1810);const(11,point);ins(43,8,11,0x1810);const(11,size);ins(43,8,11,0x1810)
    rectangle(0,0,240<<16|320);rectangle(0x0000ff,96<<16|64,8<<16|8)
    const(11,0x6000ff00);ins(9,0,9,64);branch('color',5,9,5);const(11,0x6000ffff)
    labels['color']=len(words);ins(43,8,11,0x1810);const(11,96<<16);emit(5<<16|11<<11|0x25|11<<21);ins(43,8,11,0x1810)
    const(11,8<<16|8);emit(0x03e00008);ins(43,8,11,0x1810)  # GP0 size in JR slot
    for i,label,op,rs,rt in fixups:words[i]=op<<26|rs<<21|rt<<16|((labels[label]-i-1)&65535)
    header=bytearray(2048);header[:8]=b'PS-X EXE';struct.pack_into('<4I',header,16,0x80010000,0,0x80010000,len(words)*4)
    return bytes(header)+struct.pack('<'+'I'*len(words),*words)


class M68K:
    def __init__(self,base):self.base=base;self.words=[];self.labels={};self.fixups=[]
    def emit(self,*v):self.words.extend(v)
    def label(self,name):self.labels[name]=len(self.words)*2
    def branch(self,name,condition=0):self.fixups.append((len(self.words),name));self.emit(0x6000|(condition<<8),0)
    def write(self,address,value,width=2):
        self.emit({1:0x13fc,2:0x33fc,4:0x23fc}[width])
        if width==4:self.emit(value>>16)
        self.emit(value&65535,address>>16,address&65535)
    def finish(self):
        for i,name in self.fixups:self.words[i+1]=(self.labels[name]-(i*2+2))&65535
        return struct.pack('>'+'H'*len(self.words),*self.words)


def genesis_game(segacd=False):
    """68000 cartridge callback with Mode 5 sprites, TH pad and SN76489 tone."""
    a=M68K(0x200)
    a.emit(0x3239,0x00ff,0xff00,0x4a41);a.branch('initialized',6);a.emit(0x323c,16)
    a.label('initialized');a.write(0xa10009,0x40,1);a.write(0xa10003,0x40,1)
    a.emit(0x1039,0x00a1,0x0003,0x0200,8);a.branch('left',6)
    a.emit(0x0c41,64);a.branch('left',7);a.emit(0x5241)
    a.label('left');a.emit(0x1039,0x00a1,0x0003,0x0200,4);a.branch('position',6)
    a.emit(0x0c41,16);a.branch('position',7);a.emit(0x5341)
    a.label('position');a.emit(0x33c1,0x00ff,0xff00,0x3401,0x0642,128)
    if segacd:a.emit(0x33c1,0x0020,0,0x3639,0x0020,2)
    else:a.emit(0x363c,1,0x0c41,64);a.branch('draw',6);a.emit(0x363c,3)
    a.label('draw')
    for reg,value in ((1,0x44),(2,0x30),(5,0x70),(7,0),(12,1),(15,2),(16,0)):
        a.write(0xc00004,0x8000|reg<<8|value)
    a.write(0xc00004,0xc0000000,4)
    for value in (0,0x0e0,0x00e,0x0ee):a.write(0xc00000,value)
    for tile in range(1,4):
        a.write(0xc00004,((0x4000+32*tile)<<16),4)
        for _ in range(16):a.write(0xc00000,0x1111*tile)
    a.write(0xc00004,0x60000003,4)
    for v in (224,1):a.write(0xc00000,v)
    a.emit(0x33c3,0x00c0,0,0x33c2,0x00c0,0)
    for v in (224,0,2,192):a.write(0xc00000,v)
    for v in (0x80,0x10,0x90):a.write(0xc00011,v,1)
    a.emit(0x4e75)
    body=a.finish();out=bytearray(0x200)
    struct.pack_into('>II',out,0,0x00fffffc,0x200);out[0x100:0x110]=b'SEGA GENESIS    '
    return bytes(out)+body


def segacd_game():
    main=genesis_game(True)[0x200:]
    sub=M68K(0x6000);sub.emit(0x3039,8,0,0x323c,1,0x0c40,64);sub.branch('color',6);sub.emit(0x323c,3)
    sub.label('color');sub.emit(0x33c1,8,2,0x4e75);sub=sub.finish()
    out=bytearray(16*2048);out[:16]=b'SEGADISCSYSTEM  ';struct.pack_into('>8I',out,0x30,0x800,len(main),0,0,0x2000,len(sub),0,0)
    out[0x800:0x800+len(main)]=main;out[0x2000:0x2000+len(sub)]=sub
    return bytes(out)


def genesis_entry_game():
    """A complete authored cartridge program: reset, call game, poll VBlank,
    loop. Unlike callback proofs the host does not call the game frame entry
    or reset the guest stack between frames. No BIOS/game code is included.
    Physical console boot has not been independently tested.
    """
    game=genesis_game()[0x200:];main=M68K(0x200);main.branch('game',1)
    main.label('wait_set');main.emit(0x3039,0x00c0,4,0x0240,8);main.branch('wait_set',7)
    main.label('wait_clear');main.emit(0x3039,0x00c0,4,0x0240,8);main.branch('wait_clear',6);main.branch('reset')
    main.labels['reset']=0
    while len(main.words)*2<0x40:main.emit(0x4e71)
    main.label('game');wrapper=main.finish()
    out=bytearray(0x200)+wrapper+game;struct.pack_into('>II',out,0,0x00fffffc,0x200);out[0x100:0x110]=b'SEGA GENESIS    '
    struct.pack_into('>II',out,0x1a0,0,len(out)-1);struct.pack_into('>H',out,0x18e,sum(struct.unpack('>'+'H'*((len(out)-0x200)//2),out[0x200:]))&65535)
    return bytes(out)


def neogeo_game():
    a=M68K(0x200)
    a.emit(0x3239,0x0010,0,0x4a41);a.branch('initialized',6);a.emit(0x323c,2)
    a.label('initialized')
    # Erase previous tile through the real VRAM address/data ports.
    a.emit(0x3401,0xeb4a,0x0642,0x700c,0x33c2,0x003c,0)
    a.write(0x3c0002,0)
    a.emit(0x1039,0x0030,0,0x0200,8);a.branch('left',6);a.emit(0x0c41,8);a.branch('left',7);a.emit(0x5241)
    a.label('left');a.emit(0x1039,0x0030,0,0x0200,4);a.branch('position',6);a.emit(0x0c41,2);a.branch('position',7);a.emit(0x5341)
    a.label('position');a.emit(0x33c1,0x0010,0,0x3401,0xeb4a,0x0642,0x700c,0x363c,1,0x0c41,8);a.branch('draw',6);a.emit(0x363c,3)
    a.label('draw');a.write(0x3c0004,1);a.write(0x3a001b,0,1)
    for i,c in enumerate((0,0x20f0,0x4f00,0x6ff0)):a.write(0x400000+2*i,c)
    a.write(0x3c0000,0x700c+8*32);a.write(0x3c0002,2)
    a.emit(0x33c2,0x003c,0,0x33c3,0x003c,2,0x4e75)
    code=bytes(0x200)+a.finish();fixed=bytes(32)+b'\x11'*32+b'\x22'*32+b'\x33'*32
    output=io.BytesIO()
    with zipfile.ZipFile(output,'w') as z:
        for name,content in (('program.p',code),('fixed.s',fixed)):
            info=zipfile.ZipInfo(name,date_time=(1980,1,1,0,0,0));info.create_system=3;info.external_attr=0o600<<16;z.writestr(info,content)
    profile={'platform':'neogeo','program':{'schema':'neogeo-p-fixed-v1','entry':0x200,'loads':[
        {'member':'program.p','sha256':hashlib.sha256(code).hexdigest(),'offset':0,'size':len(code),'encoding':'big-endian'}]},
        'fixed':{'member':'fixed.s','size':len(fixed),'sha256':hashlib.sha256(fixed).hexdigest()}}
    return output.getvalue(),profile


def homebrew_fixture(platform):
    if platform in ('psp','ps2'):return sony_game(platform)
    if platform=='neogeo':return neogeo_game()
    functions={'nds':ds_game,'ps1':ps1_game,'genesis':genesis_entry_game,'sega-cd':segacd_game,'pce':pce_game}
    data=functions[platform]() if platform in functions else sh_game(platform)
    profile={'platform':platform}
    if platform=='genesis':profile['execution']='entry'
    if platform=='ps1':profile['callbacks']={'r3000a':{'frame':0x80010000}}
    if platform=='sega-cd':profile['mapping']={'ip':{'address':0xff0000,'entry':0xff0000},'sp':{'address':0x6000,'entry':0x6000}}
    return data,profile


class HUC:
    def __init__(self):self.data=bytearray();self.labels={};self.fixups=[]
    def emit(self,*v):self.data.extend(v)
    def label(self,n):self.labels[n]=len(self.data)
    def branch(self,n,op):self.fixups.append((len(self.data),n));self.emit(op,0)
    def lda(self,n):self.emit(0xa9,n)
    def store(self,a):self.emit(0x8d,a&255,a>>8)
    def load(self,a):self.emit(0xad,a&255,a>>8)
    def write(self,a,v):self.lda(v);self.store(a)
    def vdc(self,reg,value):self.emit(3,reg,0x13,value&255,0x23,value>>8)
    def finish(self):
        for i,name in self.fixups:
            delta=self.labels[name]-i-2;assert -128<=delta<=127;self.data[i+1]=delta&255
        out=self.data+bytes(8192-len(self.data));struct.pack_into('<H',out,8190,0xe000);return bytes(out)


def pce_game():
    """Original HuC6280 tile quest with VDC/VCE, SEL pad and PSG channel 0."""
    a=HUC();a.emit(0xd8);a.lda(255);a.emit(0x53,1);a.lda(248);a.emit(0x53,2)
    a.load(0x20a0);a.branch('initialized',0xd0);a.lda(2);a.store(0x20a0)
    a.label('initialized');a.vdc(0,0x180);a.emit(3,0);a.load(0x20a0);a.emit(0x18,0x69,0x80);a.store(2);a.lda(1);a.store(3);a.vdc(2,0)
    a.write(0x1000,1);a.load(0x1000);a.emit(0x29,2);a.branch('left',0xd0)
    a.load(0x20a0);a.emit(0xc9,8);a.branch('left',0xf0);a.emit(0x18,0x69,1);a.store(0x20a0)
    a.label('left');a.load(0x1000);a.emit(0x29,8);a.branch('position',0xd0)
    a.load(0x20a0);a.emit(0xc9,2);a.branch('position',0xf0);a.emit(0x38,0xe9,1);a.store(0x20a0)
    a.label('position')
    for reg,value in ((5,0x80),(9,0),(13,223)):a.vdc(reg,value)
    a.write(0x402,0);a.write(0x403,0)
    for color in (0,0x1c0,0x38,0x1f8):a.write(0x404,color&255);a.write(0x405,color>>8)
    for tile,pattern in ((0x40,0x00ff),(0x41,0xff00),(0x42,0xffff)):
        a.vdc(0,tile*16);a.emit(3,2)
        for _ in range(8):a.emit(0x13,pattern&255,0x23,pattern>>8)
        for _ in range(8):a.emit(0x13,0,0x23,0)
    a.vdc(0,0x188);a.vdc(2,0x41)
    a.emit(3,0);a.load(0x20a0);a.emit(0x18,0x69,0x80);a.store(2);a.lda(1);a.store(3)
    a.load(0x20a0);a.emit(0xc9,8);a.branch('normal',0xd0);a.lda(0x42);a.branch('selected',0x80)
    a.label('normal');a.lda(0x40)
    a.label('selected');a.emit(3,2);a.store(2);a.lda(0);a.store(3)
    a.write(0x800,0);a.write(0x801,255);a.write(0x805,255);a.write(0x804,0)
    for i in range(32):a.write(0x806,31 if i<16 else 0)
    a.write(0x802,0);a.write(0x803,1);a.write(0x804,0x9f);a.emit(0x60)
    return a.finish()


class MIPS:
    def __init__(self,base):self.base=base;self.words=[];self.labels={};self.fixups=[]
    def emit(self,*v):self.words.extend(v)
    def label(self,n):self.labels[n]=self.base+len(self.words)*4
    def ins(self,op,rs,rt,imm):self.emit(op<<26|rs<<21|rt<<16|(imm&65535))
    def alu(self,fn,rd,rs,rt=0,shift=0):self.emit(rs<<21|rt<<16|rd<<11|shift<<6|fn)
    def mov(self,rd,rs):self.alu(0x21,rd,rs)
    def const(self,r,n):self.ins(15,0,r,n>>16);self.ins(13,r,r,n&65535)
    def branch(self,label,rs,rt=0,ne=False):self.fixups.append((len(self.words),label,5 if ne else 4,rs,rt));self.emit(0,0)
    def call(self,label):self.fixups.append((len(self.words),label,3,0,0));self.emit(0,0)
    def load(self,reg,base,offset=0,width=4):self.ins({1:36,2:37,4:35}[width],base,reg,offset);self.emit(0)
    def store(self,reg,base,offset=0,width=4):self.ins({1:40,2:41,4:43}[width],base,reg,offset)
    def finish(self):
        for i,label,op,rs,rt in self.fixups:
            target=self.labels[label]
            self.words[i]=(op<<26)|((target>>2)&0x3ffffff) if op==3 else (op<<26|rs<<21|rt<<16|(((target-self.base)//4-i-1)&65535))
        return struct.pack('<'+'I'*len(self.words),*self.words)


def sony_game(platform):
    """Original game callback plus explicitly reviewed SDK/firmware ABI stubs.

    These two are ABI integration fixtures, not independently boot-tested PSP
    or PS2 applications. The stub substitutions and absent boot/IOP are reported
    in every receipt; no complete console compatibility is inferred from them.
    """
    psp=platform=='psp';base=0x08800000 if psp else 0x00100000;a=MIPS(base);a.mov(16,31)
    state=0x08820000 if psp else 0x00150000
    a.const(18,state);a.load(17,18);a.branch('initialized',17,ne=True);a.const(17,16)
    a.label('initialized')
    if psp:
        a.const(4,0x04000000);a.const(5,512);a.const(6,3);a.const(7,1);a.call('display')
        a.const(4,state+16);a.const(5,1);a.call('pad');a.load(19,18,20)
        a.const(21,0x04000000+96*2048);a.alu(0,4,0,17,2);a.alu(0x21,4,4,21);a.const(5,0);a.const(6,2016);a.call('draw')
    else:
        a.const(4,0);a.const(5,0);a.const(6,state+16);a.call('pad');a.load(19,18,18,2)
    a.ins(12,19,8,0x20);a.branch('left',8,ne=not psp);a.const(9,64);a.branch('left',17,9);a.ins(9,17,17,1)
    a.label('left');a.ins(12,19,8,0x80);a.branch('position',8,ne=not psp);a.const(9,16);a.branch('position',17,9);a.ins(9,17,17,-1)
    a.label('position')
    if psp:
        a.const(4,0x04000000+96*2048+64*4);a.const(5,0xff0000ff);a.call('draw')
        a.alu(0,4,0,17,2);a.alu(0x21,4,4,21);a.const(5,0xff00ff00);a.const(9,64);a.branch('color',17,9,ne=True);a.const(5,0xff00ffff)
        a.label('color');a.call('draw')
        # Original guest code produces a 512-sample PCM16 square wave.
        a.const(8,0);a.const(9,state+0x1000)
        a.label('wave');a.ins(12,8,10,16);a.const(11,0x2000);a.branch('sample',10);a.const(11,0xe000)
        a.label('sample');a.store(11,9,width=2);a.ins(9,9,9,2);a.ins(9,8,8,1);a.ins(11,8,10,512);a.branch('wave',10,ne=True)
        a.const(4,0xffffffff);a.const(5,512);a.const(6,0x10);a.call('reserve')
        a.const(4,0);a.const(5,0x8000);a.const(6,0x8000);a.const(7,state+0x1000);a.call('audio')
    else:
        a.const(22,0x00140000)
        def word(offset,value=None,reg=None):
            if reg is None:
                if value:a.const(9,value);reg=9
                else:reg=0
            a.store(reg,22,offset)
        word(0,0x800b);word(4,0x10000000);word(8,0xe);word(12,0)
        entries=[(0x4c,0x50000),(0,6)]
        for color,x0,y0,x1,y1 in ((0,0,0,320,240),(0xff,64,96,72,104),(None,None,96,None,104)):
            entries += [(1,color),(5,None if x0 is None else x0<<4|y0<<20),(5,None if x1 is None else x1<<4|y1<<20)]
        for i,(reg,value) in enumerate(entries):
            off=16*(i+1)
            if value is None:
                if reg==1:
                    a.const(9,0xff00);a.const(10,64);a.branch('gs_color',17,10,ne=True);a.const(9,0xffff);a.label('gs_color')
                else:
                    a.mov(9,17)
                    if i==len(entries)-1:a.ins(9,9,9,8)
                    a.alu(0,9,0,9,4);a.const(10,(104 if i==len(entries)-1 else 96)<<20);a.alu(0x25,9,9,10)
                word(off,reg=9)
            else:word(off,value)
            word(off+4,0);word(off+8,reg);word(off+12,0)
        for addr,value in ((0x1000e000,1),(0x1000a010,0x00140000),(0x1000a020,12),(0x1000a000,0x101)):
            a.const(8,addr);a.const(9,value);a.store(9,8)
    a.mov(31,16);a.emit(0x03e00008);a.store(17,18)  # persist position in JR slot
    if psp:
        a.label('draw');a.const(8,8)
        a.label('row');a.const(9,8)
        a.label('column');a.store(5,4);a.ins(9,4,4,4);a.ins(9,9,9,-1);a.branch('column',9,ne=True)
        a.alu(0x21,4,4,6);a.ins(9,8,8,-1);a.branch('row',8,ne=True);a.emit(0x03e00008,0)
    bindings={}
    for label,name in ([('pad','sceCtrl:1f803938'),('display','sceDisplay:289d82fe'),('reserve','sceAudio:5ec81c55'),('audio','sceAudio:13f592bc')] if psp else [('pad','ps2sdk:padRead')]):
        a.label(label);bindings[hex(a.labels[label])]=name;a.emit(0x03e00008,0)
    code=a.finish();out=bytearray(128);out[:7]=b'\x7fELF\x01\x01\x01'
    struct.pack_into('<HHIIIIIHHHHHH',out,16,2,8,1,base,52,0,0x00a20000 if psp else 0x00920000,52,32,1,0,0,0)
    struct.pack_into('<8I',out,52,1,128,base,0,len(code),len(code),5,4)
    return bytes(out)+code,{'platform':platform,'services':bindings}


class SH:
    def __init__(self,base,little=False):self.base=base;self.little=little;self.words=[];self.labels={};self.fixups=[];self.literals=[]
    def emit(self,*v):self.words.extend(v)
    def label(self,n):self.labels[n]=self.base+len(self.words)*2
    def literal(self,r,n):self.literals.append((len(self.words),r,n));self.emit(0)
    def mov(self,r,n):
        if -128<=n<=127:self.emit(0xe000|(r<<8)|(n&255))
        else:self.literal(r,n)
    def branch(self,label,cond=None,link=False,slot=0x0009):
        self.fixups.append((len(self.words),label,cond,link));self.emit(0)
        if cond is None:self.emit(slot)
    def write(self,address,value,width=2):self.literal(1,address);self.literal(0,value);self.emit(0x2100|{1:0,2:1,4:2}[width])
    def load(self,reg,address,width=2):self.literal(1,address);self.emit(0x6000|(reg<<8)|0x10|{1:0,2:1,4:2}[width])
    def finish(self):
        for i,label,cond,link in self.fixups:
            delta=(self.labels[label]-(self.base+2*i+4))//2
            if cond is None:
                assert -2048<=delta<=2047;self.words[i]=(0xb000 if link else 0xa000)|(delta&4095)
            else:
                assert -128<=delta<=127;self.words[i]=(0x8900 if cond else 0x8b00)|(delta&255)
        while (self.base+len(self.words)*2)&3:self.words.append(9)
        for i,r,n in self.literals:
            address=self.base+len(self.words)*2;origin=(self.base+i*2+4)&~3;delta=(address-origin)//4
            assert 0<=delta<=255,(i,r,delta)
            self.words[i]=0xd000|(r<<8)|delta
            self.words.extend((n&65535,n>>16) if self.little else (n>>16,n&65535))
        return struct.pack(('<' if self.little else '>')+'H'*len(self.words),*self.words)


def fixed_sh_elf(code,base,little):
    endian='<' if little else '>';ident=b'\x7fELF\x01'+(b'\x01' if little else b'\x02')+b'\x01'+bytes(9)
    h=struct.pack(endian+'16sHHIIIIIHHHHHH',ident,2,42,1,base,52,0,9 if little else 2,52,32,1,0,0,0)
    p=struct.pack(endian+'8I',1,84,base,base,len(code),len(code),5,4)
    return h+p+code


def sh_game(platform):
    """Unrelated hardware paths for the same original assembly game rules.

    32X: real 68000 TH-pad callback passes input to master SH2 via COMM0.
    Saturn: SH2 requests one digital pad through SMPC and draws VDP2 bitmap.
    Dreamcast: SH4 issues a Maple condition DMA and draws a PVR framebuffer.
    These are reviewed frame callbacks, not firmware/disc boot fixtures.
    """
    little=platform=='dreamcast';base=0x8c010000 if little else 0x06004000 if platform=='saturn' else 0x06000000
    a=SH(base,little);a.emit(0x0e2a)
    state=0x8c030000 if little else 0x06020000
    a.load(5,state);a.mov(4,0);a.emit(0x3540);a.branch('initialized',False);a.mov(5,16)
    a.label('initialized')
    if platform=='sega-32x':
        a.write(0x20004100,2)
        a.literal(1,0x24000000);a.literal(0,256);a.literal(2,224)
        a.label('lines');a.emit(0x2101,0x7102,0x72ff,0x3240);a.branch('lines',False)
        a.literal(1,0x24000000+192);a.literal(0,0x400);a.mov(2,8);a.literal(6,320)
        a.label('visible_lines');a.emit(0x2101,0x7102,0x306c,0x72ff,0x3240);a.branch('visible_lines',False)
        row=0x24000800;stride=640;green,red,yellow=0x3e0,0x1f,0x3ff
    elif platform=='saturn':
        for reg,value in ((0,0x8000),(0x20,1),(0x28,0x32)):a.write(0x25f80000+reg,value)
        row=0x25e00000+96*1024;stride=1024;green,red,yellow=0x83e0,0x801f,0x83ff
    else:
        a.write(0xa05f8044,5,4);a.write(0xa05f8050,0,4);a.write(0xa05f805c,(159|(239<<10)|(1<<20)),4)
        row=0xa5000000+96*640;stride=640;green,red,yellow=0x7e0,0xf800,0xffe0
    a.literal(11,row);a.literal(10,stride-16)
    a.emit(0x6153,0x4100,0x31bc);a.mov(0,0);a.branch('draw',link=True)
    if platform=='sega-32x':a.load(7,0x20004020)
    elif platform=='saturn':
        for address,value in ((0x20100001,0),(0x20100003,8),(0x20100005,0xf0),(0x20100063,1),(0x2010001f,0x10)):a.write(address,value,1)
        a.load(7,0x20100025,1)
    else:
        for address,value in ((0x8c021000,0x80000001),(0x8c021004,0x0c022000),(0x8c021008,0x01002009),(0x8c02100c,0x01000000),
                              (0xa05f6c04,0x0c021000),(0xa05f6c14,1),(0xa05f6c18,1)):a.write(address,value,4)
        a.load(7,0x8c022008)
    a.mov(8,64);a.mov(9,16);a.emit(0x6073,0xc900|(0x80 if little else 8));a.emit(0x3040);a.branch('left',False)
    a.emit(0x3580);a.branch('left',True);a.emit(0x7501)
    a.label('left');a.emit(0x6073,0xc900|(0x40 if little else 4),0x3040);a.branch('position',False)
    a.emit(0x3590);a.branch('position',True);a.emit(0x75ff)
    a.label('position');a.literal(1,state);a.emit(0x2151)
    a.literal(1,row+128);a.literal(0,red);a.branch('draw',link=True)
    a.emit(0x6153,0x4100);a.literal(0,green);a.emit(0x3580);a.branch('color',False);a.literal(0,yellow)
    a.label('color');a.branch('draw',link=True,slot=0x31bc);a.emit(0x4e2a,0x000b,0x0009)
    a.label('draw');a.mov(2,8)
    a.label('draw_row');a.mov(3,8)
    a.label('draw_col');a.emit(0x2101,0x7102,0x73ff,0x3340);a.branch('draw_col',False)
    a.emit(0x31ac,0x72ff,0x3240);a.branch('draw_row',False);a.emit(0x000b,0x0009)
    code=a.finish()
    if platform!='sega-32x':return fixed_sh_elf(code,base,little)
    main=M68K(0x200);main.write(0xa10009,0x40,1);main.write(0xa10003,0x40,1)
    main.emit(0x7000,0x1039,0x00a1,3,0x33c0,0x00a1,0x5120)
    for value in (0x80,0x10,0x90):main.write(0xc00011,value,1)
    main.emit(0x4e75)
    main_code=main.finish();out=bytearray(0x400)
    struct.pack_into('>II',out,0,0x00fffffc,0x200);out[0x100:0x110]=b'SEGA 32X        ';out[0x200:0x200+len(main_code)]=main_code
    out[0x3c0:0x3d0]=b'PIXEL QUEST     ';struct.pack_into('>4I',out,0x3d4,0x400,base,len(code),base)
    return bytes(out)+code

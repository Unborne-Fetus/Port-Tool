"""Original hardware fixtures, generated privately by tests. No bundled ROMs."""


class Assembler:
    def __init__(self,base):self.base,self.data,self.labels,self.fixups=base,bytearray(),{},[]
    def emit(self,*values):self.data.extend(values)
    def label(self,name):self.labels[name]=self.base+len(self.data)
    def branch(self,op,label):self.emit(op,0);self.fixups.append((len(self.data)-1,label,1))
    def jump(self,label):self.emit(0x4c,0,0);self.fixups.append((len(self.data)-2,label,2))
    def finish(self):
        for offset,name,width in self.fixups:
            value=self.labels[name] if width==2 else self.labels[name]-self.base-offset-1
            if width==1 and not -128<=value<=127:raise ValueError('Fixture branch out of range')
            self.data[offset:offset+width]=(value&((1<<(8*width))-1)).to_bytes(width,'little')
        return self.data


def fixture(platform):
    """Input moves a marker toward a goal. Runs actual cartridge-side code."""
    base=0xf000 if platform=='atari2600' else 0x4000 if platform=='atari5200' else 0xc000
    a=Assembler(base)
    a.emit(0x78,0xd8,0xa2,0xff,0x9a) # SEI, CLD, LDX #255, TXS
    def store(address,value):a.emit(0xa9,value,0x8d,address&255,address>>8)
    position=0x80 if platform=='atari2600' else 0x20 if platform=='atari5200' else 0x80
    store(position,16)
    if platform=='atari2600':
        store(0x06,0xc8);store(0x09,0);store(0x1b,255)
    elif platform=='atari5200':
        # A display list with a load-memory instruction followed by 191
        # one-row mode-F commands. The final JVB waits for the next frame.
        store(0xd402,0);store(0xd403,0x20);store(0xd400,0x22)
        store(0xc017,0xc8);store(0xc01a,0)
        store(0x2000,0x4f);store(0x2001,0);store(0x2002,0)
        a.emit(0xa2,191,0xa9,15);a.label('list');a.emit(0x9d,0x02,0x20,0xca);a.branch(0xd0,'list')
        store(0x20c2,0x41);store(0x20c3,0);store(0x20c4,0x20)
    else:
        store(0x20,0);store(0x21,0xc8);store(0x2c,0x18);store(0x30,0);store(0x3c,64)
        for i in range(12):
            store(0x1800+3*i,15);store(0x1801+3*i,0x19);store(0x1802+3*i,0 if i==6 else 0x20)
        for addr,v in ((0x1900,0),(0x1901,0x1e),(0x1902,0xf0),(0x1903,16),(0x1905,0),(0x1921,0)):
            store(addr,v)
    a.label('frame')
    if platform=='atari2600':
        store(1,2);store(0,2)
        for _ in range(3):store(2,0)
        store(0,0)
    elif platform=='atari5200':
        a.label('vblank1');a.emit(0xad,0x0b,0xd4,0xc9,120);a.branch(0x90,'vblank1')
        a.label('vblank2');a.emit(0xad,0x0b,0xd4,0xc9,120);a.branch(0xb0,'vblank2')
    else:
        a.label('vblank1');a.emit(0xad,0x28,0x00);a.branch(0x10,'vblank1')
        a.label('vblank2');a.emit(0xad,0x28,0x00);a.branch(0x30,'vblank2')
    # Clear previous position on the 5200 bitmap.
    if platform=='atari5200':a.emit(0xa6,position,0xa9,0,0x9d,0x00,0x0f)
    a.emit(0xa5,position,0xc9,64);a.branch(0xb0,'goal')
    if platform=='atari5200':a.emit(0xad,0x00,0xe8,0xc9,160);a.branch(0x90,'no_right')
    else:a.emit(0xad,0x80,0x02,0x29,128);a.branch(0xd0,'no_right')
    a.emit(0xe6,position)
    a.label('no_right');a.emit(0xa5,position,0xc9,64);a.branch(0x90,'draw')
    a.label('goal')
    store(0x06 if platform=='atari2600' else 0xc017 if platform=='atari5200' else 0x21,0x28)
    a.label('draw')
    if platform=='atari2600':
        # The position controls the time of RESP0 after WSYNC. Limit the
        # delay to one scanline and draw a short horizontal player strip.
        store(1,0);store(2,0);a.emit(0xa5,position,0x4a,0x4a,0x4a,0xaa)
        a.label('delay');a.emit(0xca);a.branch(0xd0,'delay');store(0x10,0)
        a.emit(0xa2,192);a.label('lines');store(2,0);a.emit(0xca);a.branch(0xd0,'lines')
    elif platform=='atari5200':a.emit(0xa6,position,0xa9,255,0x9d,0x00,0x0f)
    else:a.emit(0xa5,position,0x8d,0x03,0x19)
    a.jump('frame')
    rom=bytearray(4096 if platform=='atari2600' else 32768 if platform=='atari5200' else 16384)
    program=a.finish();rom[:len(program)]=program
    profile={'platform':platform}
    if platform=='atari5200':profile['entry']=base
    else:rom[-4:-2]=base.to_bytes(2,'little')
    if platform=='atari7800':
        for row in range(16):rom[0x3000+row*256:0x3002+row*256]=b'\x55\x55'
        header=bytearray(128);header[0]=1;header[1:10]=b'ATARI7800'
        header[49:53]=len(rom).to_bytes(4,'big');header[100:128]=b'ACTUAL CART DATA STARTS HERE'
        rom=header+rom
    return bytes(rom),profile

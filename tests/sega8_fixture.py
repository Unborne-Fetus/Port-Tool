"""Public-domain synthetic Sega 8-bit controller/goal ROM, no external assets."""
from pathlib import Path
import sys


def controller_game(handheld=False):
    rom=bytearray(32768); code=bytearray(); labels={}; branches=[]
    def put(*data): code.extend(data)
    def out(port,n): put(0x3e,n,0xd3,port)
    def vdp(a): out(0xbf,a&255);out(0xbf,a>>8)
    def reg(r,val):vdp(0x8000+256*r+val)
    def branch(op,name):
        branches.append((len(code)+1,name));put(op,0)
    def label(name):labels[name]=len(code)
    put(0xf3,0x31,0xf0,0xdf) # DI; LD SP,$dff0
    reg(0,4);reg(1,0x40);reg(2,14);reg(5,126)
    def palette(color,sms,gg):
        vdp(0xc000+(2*color if handheld else color))
        if handheld:out(0xbe,gg&255);out(0xbe,gg>>8)
        else:out(0xbe,sms)
    palette(17,3,0x00f);palette(18,12,0x0f0)
    vdp(0x4020)
    for tile in (1,2):
        for _ in range(8):
            for n in range(4):out(0xbe,255 if n==tile-1 else 0)
    vdp(0x7f00)
    for b in (95,95,208):out(0xbe,b)
    vdp(0x7f82)
    out(0xbe,160);out(0xbe,2)
    put(0x3e,80,0x32,0x00,0xc0) # X at $c000.
    for b in (0x80,0x12,0x9f):out(0x7f,b)
    label("draw")
    vdp(0x7f80);put(0x3a,0x00,0xc0,0xd3,0xbe);out(0xbe,1)
    label("frame")
    put(0xdb,0xbf,0xe6,0x80);branch(0x28,"frame")
    put(0xdb,0xdc,0xe6,8);branch(0x20,"left")
    put(0x3a,0x00,0xc0,0xfe,160);branch(0x28,"win")
    put(0xc6,4,0x32,0x00,0xc0)
    out(0x7f,0x98);branch(0x18,"draw")
    label("left")
    out(0x7f,0x9f)
    put(0xdb,0xdc,0xe6,4);branch(0x20,"draw")
    put(0x3a,0x00,0xc0,0xfe,48);branch(0x28,"draw")
    put(0xd6,4,0x32,0x00,0xc0);branch(0x18,"draw")
    label("win")
    palette(17,0x30,0xf00) # reaching goal turns sprite blue.
    out(0x7f,0x9f);branch(0x18,"draw")
    for pos,name in branches:
        delta=labels[name]-pos-1
        if not -128<=delta<=127:
            raise AssertionError((name,delta))
        code[pos]=delta&255
    rom[:len(code)]=code
    rom[0x7ff0:0x7ff8]=b"TMR SEGA"
    rom[0x7fff]=0x6c if handheld else 0x4c
    checksum=sum(rom[:0x7ff0])&65535
    rom[0x7ffa:0x7ffc]=checksum.to_bytes(2,"little")
    return bytes(rom)


if __name__=="__main__":
    Path(sys.argv[1]).write_bytes(controller_game(sys.argv[2]=="gg"))

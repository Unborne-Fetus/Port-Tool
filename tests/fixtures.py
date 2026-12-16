"""Small original test programs, not commercial game data."""
import struct


def dol(entry=0x80003100,value=42):
    h=bytearray(0x100)
    for off,n in [(0,0x100),(0x48,entry),(0x90,8),(0xe0,entry)]:struct.pack_into(">I",h,off,n)
    return bytes(h)+struct.pack(">II",0x38600000|(value&0xffff),0x4e800020)


def n64(order="z64"):
    b=bytearray(0x1100);b[:4]=bytes.fromhex("80371240");struct.pack_into(">I",b,8,0x80000400)
    b[0x20:0x34]=b"PORT TOOL TEST      ";b[0x1000:0x100c]=bytes.fromhex("2402000703e0000800000000")
    if order=="v64":b[0::2],b[1::2]=b[1::2],b[0::2]
    elif order=="n64":
        for i in range(0,len(b),4):b[i:i+4]=b[i:i+4][::-1]
    return bytes(b)


def elf64():
    h=bytearray(0x108);h[:16]=b"\x7fELF\x02\x01\x01"+bytes(9)
    struct.pack_into("<HHIQQQIHHHHHH",h,16,2,62,1,0x400100,64,0,0,64,56,1,64,0,0)
    struct.pack_into("<IIQQQQQQ",h,64,1,5,0x100,0x400100,0x400100,8,8,0x1000)
    h[0x100:0x108]=bytes.fromhex("b82a000000c39090")
    return bytes(h)


def pe64():
    h=bytearray(0x208);h[:2]=b"MZ";struct.pack_into("<I",h,0x3c,0x80);h[0x80:0x84]=b"PE\0\0"
    struct.pack_into("<HHIIIHH",h,0x84,0x8664,1,0,0,0,0xf0,0x22)
    struct.pack_into("<H",h,0x98,0x20b);struct.pack_into("<I",h,0xa8,0x1000);struct.pack_into("<Q",h,0xb0,0x140000000)
    s=0x188;h[s:s+8]=b".text\0\0\0";struct.pack_into("<IIII",h,s+8,8,0x1000,8,0x200);struct.pack_into("<I",h,s+36,0x60000020)
    h[0x200:]=bytes.fromhex("b82a000000c39090");return bytes(h)


def disc():
    h=bytearray(0x1000);h[:6]=b"PT0E00";h[0x1c:0x20]=bytes.fromhex("c2339f3d");h[0x20:0x2a]=b"Test Disc\0"
    program=dol();h[0x500:0x500+len(program)]=program
    table=struct.pack(">IIIIII",0x01000000,0,2,0,0x900,4)+b"data.bin\0"
    struct.pack_into(">III",h,0x420,0x500,0x800,len(table));h[0x800:0x800+len(table)]=table;h[0x900:0x904]=b"TEST"
    return bytes(h)

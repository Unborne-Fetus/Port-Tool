"""Offline C emission for a reviewed Z80 startup subset, with explicit stops."""
from __future__ import annotations

import hashlib
import re
from pathlib import Path

from .z80 import inspect_z80

_ABI_TYPES = """/* Offline Z80 startup subset. No opcode dispatch or CPU interpreter. */
#include <stdint.h>
typedef uint8_t (*PortToolZ80Read)(void *, uint16_t);
typedef void (*PortToolZ80Write)(void *, uint16_t, uint8_t);
typedef struct {
    uint16_t pc, sp, ix, iy, wz;
    uint8_t a, f, b, c, d, e, h, l, interrupt_mode, iff;
    uint8_t a_alt, f_alt, b_alt, c_alt, d_alt, e_alt, h_alt, l_alt;
    uint8_t ei_delay, halted, q_mask, r;
    uint64_t cycles;
    PortToolZ80Read read_port;
    PortToolZ80Write write_port;
} PortToolZ80;
/* Hosts call this for idle HALT fetches they schedule outside the C core. */
static inline void porttool_z80_m1(PortToolZ80 *s, unsigned fetches) {
    s->r=(uint8_t)((s->r&0x80)|((s->r+fetches)&0x7f));
}
enum { PORTTOOL_Z80_UNSUPPORTED = 1, PORTTOOL_Z80_BUDGET = 2,
       PORTTOOL_Z80_HALT_NEEDS_INTERRUPT = 3 };
"""

_ABI_BODY = """static inline uint8_t porttool_z80_szp(uint8_t v) {
    unsigned p = v ^ (v >> 4);
    p = p ^ (p >> 2);
    p = p ^ (p >> 1);
    return (v & 0xa8) | (v == 0 ? 0x40 : 0) | ((p & 1) ? 0 : 4);
}
static inline uint8_t porttool_z80_incdec(PortToolZ80 *s, uint8_t old, unsigned dec) {
    uint8_t v = (uint8_t)(dec ? old - 1 : old + 1);
    s->f = (s->f & 1) | (v & 0xa8) | (v == 0 ? 0x40 : 0) |
           ((old & 15) == (dec ? 0 : 15) ? 0x10 : 0) |
           (old == (dec ? 0x80 : 0x7f) ? 4 : 0) | (dec ? 2 : 0);
    return v;
}
static inline void porttool_z80_add(PortToolZ80 *s, uint8_t n, unsigned with_carry) {
    unsigned a = s->a, carry = with_carry && (s->f & 1);
    unsigned total = a + n + carry;
    uint8_t v = (uint8_t)total;
    s->f = (v & 0xa8) | (v == 0 ? 0x40 : 0) | ((a ^ n ^ v) & 0x10) |
           ((~(a ^ n) & (a ^ v) & 0x80) ? 4 : 0) | (total > 255 ? 1 : 0);
    s->a = v;
}
static inline void porttool_z80_subtract(PortToolZ80 *s, uint8_t n, unsigned with_carry, unsigned only_compare) {
    unsigned a = s->a, carry = with_carry && (s->f & 1);
    uint8_t v = (uint8_t)(a - n - carry);
    s->f = (v & 0x80) | ((only_compare ? n : v) & 0x28) | (v == 0 ? 0x40 : 0) |
           ((a ^ n ^ v) & 0x10) | (((a ^ n) & (a ^ v) & 0x80) ? 4 : 0) |
           2 | (a < n + carry ? 1 : 0);
    if (!only_compare) s->a = v;
}
static inline void porttool_z80_swap(uint8_t *a, uint8_t *b) {
    uint8_t v=*a; *a=*b; *b=v;
}
static inline void porttool_z80_push(PortToolZ80 *s, void *bus,
                                   PortToolZ80Write write8, uint16_t value) {
    write8(bus, --s->sp, (uint8_t)(value >> 8));
    write8(bus, --s->sp, (uint8_t)value);
}
static inline uint16_t porttool_z80_pop(PortToolZ80 *s, void *bus, PortToolZ80Read read8) {
    uint8_t lo=read8(bus,s->sp++);
    return (read8(bus,s->sp++) << 8) | lo;
}
static inline void porttool_z80_logic(PortToolZ80 *s, uint8_t n, unsigned mode) {
    if (mode==0) s->a &= n;
    else if (mode==1) s->a ^= n;
    else s->a |= n;
    s->f = porttool_z80_szp(s->a) | (mode==0 ? 0x10 : 0);
}
static inline void porttool_z80_rotate_a(PortToolZ80 *s, unsigned type) {
    unsigned add;
    unsigned carry = type & 1 ? s->a & 1 : s->a >> 7;
    unsigned into = type >= 2 ? s->f & 1 : carry;
    add = type & 1 ? (s->a >> 1) | (into << 7) : (s->a << 1) | into;
    s->a=(uint8_t)add;
    s->f=(s->f & 0xc4) | (s->a & 0x28) | carry;
}
static inline void porttool_z80_hl_alu(PortToolZ80 *s, uint16_t n, unsigned mode) {
    unsigned old=(s->h << 8) | s->l, carry=mode != 0 && (s->f & 1);
    unsigned total=mode==2 ? old - n - carry : old + n + carry;
    s->wz=(uint16_t)(old+1);
    uint16_t v=(uint16_t)total;
    unsigned flags=((v >> 8) & 0x28) | (((old ^ n ^ v) & 0x1000) ? 0x10 : 0);
    if (mode==0) flags |= s->f & 0xc4;
    else {
        flags |= ((v >> 8) & 0x80) | (v==0 ? 0x40 : 0);
        if (mode==1 && (~(old ^ n) & (old ^ v) & 0x8000)) flags |= 4;
        if (mode==2 && ((old ^ n) & (old ^ v) & 0x8000)) flags |= 4;
    }
    if (mode==2) flags |= 2 | (old < n + carry ? 1 : 0);
    else if (total > 65535) flags |= 1;
    s->h=(uint8_t)(v >> 8); s->l=(uint8_t)v; s->f=(uint8_t)flags;
}
static inline unsigned porttool_z80_copy_byte(PortToolZ80 *s, void *bus, PortToolZ80Read read8,
                                             PortToolZ80Write write8, unsigned dec) {
    uint16_t src=(s->h<<8)|s->l, dst=(s->d<<8)|s->e, count=(s->b<<8)|s->c;
    uint8_t byte = read8(bus,src);
    write8(bus,dst,byte);
    src += dec ? -1 : 1;
    dst += dec ? -1 : 1;
    --count;
    s->h=(uint8_t)(src>>8);s->l=(uint8_t)src;
    s->d=(uint8_t)(dst>>8);s->e=(uint8_t)dst;
    s->b=(uint8_t)(count>>8);s->c=(uint8_t)count;
    unsigned sum=s->a+byte;
    s->f=(s->f & 0xc1) | (sum&8) | ((sum&2)<<4) | (count ? 4 : 0);
    return count;
}
static inline uint8_t porttool_z80_cb_rotate(PortToolZ80 *s, uint8_t v, unsigned m) {
    unsigned carry=m & 1 ? v & 1 : v >> 7;
    if (m==0) v=(uint8_t)((v<<1)|carry);
    else if (m==1) v=(uint8_t)((v>>1)|(carry<<7));
    else if (m==2) v=(uint8_t)((v<<1)|(s->f&1));
    else if (m==3) v=(uint8_t)((v>>1)|((s->f&1)<<7));
    else if (m==4) v=(uint8_t)(v<<1);
    else if (m==5) v=(uint8_t)((v>>1)|(v&0x80));
    else v >>= 1;
    s->f=porttool_z80_szp(v)|carry;
    return v;
}
static inline void porttool_z80_cb_test(PortToolZ80 *s,uint8_t v,unsigned bit) {
    unsigned set=v&(1u<<bit);
    s->f=(s->f&1)|0x10|(v&0x28)|(set ? (bit==7 ? 0x80 : 0) : 0x44);
}
/* Board timing and delivery are the caller's responsibility. 1=accepted,
 * 0=temporarily masked, -1=unsupported maskable interrupt mode. */
int porttool_z80_interrupt(PortToolZ80 *s, unsigned nmi, void *bus, PortToolZ80Write write8) {
    if (!nmi && (!(s->iff & 1) || s->ei_delay)) return 0;
    if (!nmi && s->interrupt_mode != 1) return -1;
    porttool_z80_m1(s,1);
    porttool_z80_push(s,bus,write8,s->pc);
    s->halted=0;
    if (nmi) {
        s->iff &= 2;
        s->pc=0x0066;
        s->cycles+=11;
    } else {
        s->iff=0;
        s->pc=0x0038;
        s->cycles+=13;
    }
    s->wz=s->pc;
    return 1;
}
static inline void porttool_z80_daa(PortToolZ80 *s) {
    uint8_t old=s->a;
    unsigned fix=0, carry=(s->f&1) || old>0x99;
    if ((s->f&0x10) || (old&15)>9) fix|=6;
    if (carry) fix|=0x60;
    s->a=(uint8_t)((s->f&2) ? old-fix : old+fix);
    s->f=(s->f&2)|porttool_z80_szp(s->a)|((old^s->a)&0x10)|carry;
}
static inline void porttool_z80_nibbles(PortToolZ80 *s, void *bus, PortToolZ80Read read8,
                                      PortToolZ80Write write8, unsigned left) {
    uint16_t address=(s->h<<8)|s->l;
    uint8_t byte=read8(bus,address), new_byte, new_a;
    if(left){new_byte=(uint8_t)((byte<<4)|(s->a&15));new_a=(s->a&0xf0)|(byte>>4);}
    else {new_byte=(uint8_t)((s->a<<4)|(byte>>4));new_a=(s->a&0xf0)|(byte&15);}
    write8(bus,address,new_byte);
    s->a=new_a;s->f=porttool_z80_szp(s->a)|(s->f&1);s->wz=address+1;
}
int porttool_z80_run(PortToolZ80 *s, unsigned budget, void *bus,
                     PortToolZ80Read read8, PortToolZ80Write write8) {
    (void)read8; (void)write8; (void)bus; (void)porttool_z80_szp;
    (void)porttool_z80_incdec; (void)porttool_z80_add; (void)porttool_z80_subtract;
    (void)porttool_z80_swap; (void)porttool_z80_push; (void)porttool_z80_pop;
    (void)porttool_z80_logic; (void)porttool_z80_rotate_a; (void)porttool_z80_hl_alu;
    (void)porttool_z80_copy_byte; (void)porttool_z80_cb_rotate; (void)porttool_z80_cb_test;
    (void)porttool_z80_daa; (void)porttool_z80_nibbles;
    for (;;) {
        if (s->halted) return PORTTOOL_Z80_HALT_NEEDS_INTERRUPT;
        if (budget == 0) return PORTTOOL_Z80_BUDGET;
        --budget;
        switch (s->pc) {
"""


_CONDITIONS = ("!(s->f&0x40)", "s->f&0x40", "!(s->f&1)", "s->f&1",
               "!(s->f&4)", "s->f&4", "!(s->f&0x80)", "s->f&0x80")


def _body(pc, data):
    op = data[0]
    fall = (pc + len(data)) & 0xFFFF
    def commit(code, cycles, target=fall):
        return f"{code} s->cycles += {cycles}; s->pc = 0x{target:04x}; break;"

    def target():
        return data[1] | (data[2] << 8)

    if op == 0xDB:  # IN A,(n): high port byte is the pre-read accumulator.
        return commit(f"if(!s->read_port) return PORTTOOL_Z80_UNSUPPORTED; "
                      f"{{uint16_t port=(s->a<<8)|0x{data[1]:02x}; "
                      f"s->a=s->read_port(bus,port); s->wz=(uint16_t)(port+1);}}",11)
    if op == 0xD3:  # OUT (n),A: full port address and unchanged flags.
        return commit(f"if(!s->write_port) return PORTTOOL_Z80_UNSUPPORTED; "
                      f"s->write_port(bus,(s->a<<8)|0x{data[1]:02x},s->a); "
                      f"s->wz=(s->a<<8)|0x{(data[1]+1)&0xff:02x};",11)
    if op == 0x00:
        return commit("", 4)
    if op == 0x76:
        return (f"s->cycles += 4; s->pc = 0x{fall:04x}; s->halted=1; s->q_mask=0x28; "
                "if (s->ei_delay) --s->ei_delay; return PORTTOOL_Z80_HALT_NEEDS_INTERRUPT;")
    if op in (0x01, 0x11, 0x21, 0x31):
        if op == 0x31:
            return commit(f"s->sp = 0x{target():04x};", 10)
        hi, lo = {0x01:"bc", 0x11:"de", 0x21:"hl"}[op]
        return commit(f"s->{hi} = 0x{data[2]:02x}; s->{lo} = 0x{data[1]:02x};", 10)
    if op < 0x40 and op & 7 == 3:
        dec=bool(op & 8)
        pair=("bc","de","hl","sp")[op >> 4]
        if pair == "sp":
            return commit(f"{'--' if dec else '++'}s->sp;", 6)
        hi,lo=pair
        if dec:
            return commit(f"if (s->{lo}-- == 0) --s->{hi};", 6)
        return commit(f"if (++s->{lo} == 0) ++s->{hi};", 6)
    if op in (0x0A, 0x1A, 0x7E):
        hi, lo = {0x0A:"bc", 0x1A:"de", 0x7E:"hl"}[op]
        extra=f" s->wz = ((s->{hi} << 8) | s->{lo}) + 1;" if op!=0x7e else ""
        return commit(f"s->a = read8(bus, (s->{hi} << 8) | s->{lo});"+extra, 7)
    if op in (0x02, 0x12, 0x77):
        hi, lo = {0x02:"bc", 0x12:"de", 0x77:"hl"}[op]
        extra=f" s->wz = (s->a << 8) | (uint8_t)(s->{lo}+1);" if op!=0x77 else ""
        return commit(f"write8(bus, (s->{hi} << 8) | s->{lo}, s->a);"+extra, 7)
    if op in (0x22,0x2A) or op==0xED and data[1]&0xc7==0x43:
        if op==0xED:
            address=data[2] | (data[3]<<8)
            pair=("bc","de","hl","sp")[(data[1]>>4)&3]
            load=bool(data[1]&8)
            cycles=20
        else:
            address=target()
            pair="hl"
            load=op==0x2A
            cycles=16
        upper=(address+1)&0xffff
        if load:
            lo=f"read8(bus,0x{address:04x})"
            hi=f"read8(bus,0x{upper:04x})"
            expr=(f"{{uint8_t lo={lo};uint8_t hi={hi}; s->sp=(hi<<8)|lo;}}" if pair=="sp"
                  else f"s->{pair[1]}={lo}; s->{pair[0]}={hi};")
        else:
            lo,hi=("s->sp", "s->sp>>8") if pair=="sp" else (f"s->{pair[1]}", f"s->{pair[0]}")
            expr=f"write8(bus,0x{address:04x},(uint8_t)({lo})); write8(bus,0x{upper:04x},(uint8_t)({hi}));"
        return commit(expr+f" s->wz=0x{upper:04x};",cycles)
    if op == 0x32:
        return commit(f"write8(bus, 0x{target():04x}, s->a); s->wz=(s->a<<8)|0x{(target()+1)&0xff:02x};", 13)
    if op == 0x3A:
        return commit(f"s->a = read8(bus, 0x{target():04x}); s->wz=0x{(target()+1)&0xffff:04x};", 13)
    registers = "bcdehl-a"
    if op < 0x40 and op & 7 == 6:
        reg = registers[op >> 3]
        if reg == "-":
            return commit(f"write8(bus, (s->h << 8) | s->l, 0x{data[1]:02x});", 10)
        return commit(f"s->{reg} = 0x{data[1]:02x};", 7)
    if 0x40 <= op <= 0x7F:
        dest, source = registers[(op >> 3) & 7], registers[op & 7]
        if dest == "-":
            return commit(f"write8(bus, (s->h << 8) | s->l, s->{source});", 7)
        if source == "-":
            return commit(f"s->{dest} = read8(bus, (s->h << 8) | s->l);", 7)
        return commit(f"s->{dest} = s->{source};", 4)
    if op < 0x40 and op & 7 in (4, 5):
        reg = registers[op >> 3]
        dec = op & 1
        if reg == "-":
            addr = "(s->h << 8) | s->l"
            return commit(f"write8(bus, {addr}, porttool_z80_incdec(s, read8(bus, {addr}), {dec}));", 11)
        return commit(f"s->{reg} = porttool_z80_incdec(s, s->{reg}, {dec});", 4)
    if (0x80 <= op <= 0x9F or 0xB8 <= op <= 0xBF
            or op in (0xC6, 0xCE, 0xD6, 0xDE, 0xFE)):
        if op >= 0xC0:
            arg, cycles = f"0x{data[1]:02x}", 7
            mode = {0xC6:0,0xCE:1,0xD6:2,0xDE:3,0xFE:7}[op]
        else:
            reg = registers[op & 7]
            arg, cycles = ("read8(bus, (s->h << 8) | s->l)", 7) if reg == "-" else (f"s->{reg}", 4)
            mode = (op >> 3) & 7
        if mode in (0,1):
            return commit(f"porttool_z80_add(s, {arg}, {mode});", cycles)
        return commit(f"porttool_z80_subtract(s, {arg}, {int(mode == 3)}, {int(mode == 7)});", cycles)
    if op == 0xCB:
        x,y,z=data[1]>>6,(data[1]>>3)&7,data[1]&7
        if x==0 and y==6:
            return None  # undocumented SLL
        reg=registers[z]
        mode=f"s->{reg}" if z!=6 else "read8(bus, (s->h<<8) | s->l)"
        if x==1:
            if z==6:
                return commit(f"porttool_z80_cb_test(s,{mode},{y}); s->f=(s->f&0xd7)|((s->wz>>8)&0x28);",12)
            return commit(f"porttool_z80_cb_test(s,{mode},{y});",8)
        if x==0:
            result=f"porttool_z80_cb_rotate(s,{mode},{y})"
        else:
            result=f"{mode} {'|' if x==3 else '& ~'} 0x{1<<y:02x}"
        if z==6:
            return commit(f"write8(bus, (s->h<<8) | s->l, {result});",15)
        return commit(f"s->{reg} = {result};",8)
    if op == 0xF3:
        return commit("s->iff = 0; s->ei_delay=0;", 4)
    if op == 0xFB:
        return commit("s->iff = 3; s->ei_delay=2;", 4)
    if op == 0xED and data[1] in (0x45,0x4D):
        return ("s->pc=s->wz=porttool_z80_pop(s,bus,read8); s->iff=(s->iff&2)|((s->iff>>1)&1);"
                " s->cycles+=14; break;")
    if 0xA0 <= op <= 0xB7 or op in (0xE6,0xEE,0xF6):
        if op >= 0xC0:
            arg,cycles=f"0x{data[1]:02x}",7
            mode={0xE6:0,0xEE:1,0xF6:2}[op]
        else:
            reg=registers[op & 7]
            arg,cycles=("read8(bus, (s->h << 8) | s->l)",7) if reg=="-" else (f"s->{reg}",4)
            mode=(op-0xA0)>>3
        return commit(f"porttool_z80_logic(s,{arg},{mode});",cycles)
    if op in (0x07,0x0F,0x17,0x1F):
        return commit(f"porttool_z80_rotate_a(s,{op >> 3});",4)
    if op == 0x27:
        return commit("porttool_z80_daa(s);",4)
    if op == 0xED and data[1] in (0x67,0x6F):
        return commit(f"porttool_z80_nibbles(s,bus,read8,write8,{int(data[1]==0x6F)});",18)
    if op == 0x2F:
        return commit("s->a ^= 0xff; s->f = (s->f & 0xc5) | (s->a & 0x28) | 0x12;",4)
    if op in (0x37,0x3F):
        carry="1" if op==0x37 else "((s->f & 1) ? 0x10 : 1)"
        return commit(f"s->f = (s->f & 0xc4) | (((s->f & s->q_mask) | s->a) & 0x28) | {carry};",4)
    if op in (0x09,0x19,0x29,0x39) or op==0xED and data[1] & 0xc7 == 0x42:
        pair=("bc","de","hl","sp")[op >> 4 if op != 0xED else (data[1] >> 4)&3]
        value=f"s->{pair}" if pair=="sp" else f"(s->{pair[0]}<<8) | s->{pair[1]}"
        mode=0 if op!=0xED else 1 if data[1]&8 else 2
        return commit(f"porttool_z80_hl_alu(s,{value},{mode});",11 if mode==0 else 15)
    if op in (0x08, 0xD9):
        regs = "af" if op == 0x08 else "bcdehl"
        return commit(" ".join(f"porttool_z80_swap(&s->{r},&s->{r}_alt);" for r in regs), 4)
    if op == 0xE3 or op in (0xDD,0xFD) and data[1]==0xE3:
        index={0xDD:"ix",0xFD:"iy"}.get(op)
        old=f"s->{index}" if index else "(s->h<<8)|s->l"
        assign=f"s->{index}=s->wz;" if index else "s->l=lo; s->h=hi;"
        return commit(f"{{uint16_t next=(uint16_t)(s->sp+1), old={old}; "
                      "uint8_t lo=read8(bus,s->sp), hi=read8(bus,next); "
                      "write8(bus,next,(uint8_t)(old>>8)); write8(bus,s->sp,(uint8_t)old); "
                      f"s->wz=(hi<<8)|lo; {assign}}}",23 if index else 19)
    if op == 0xEB:
        return commit("porttool_z80_swap(&s->d,&s->h); porttool_z80_swap(&s->e,&s->l);", 4)
    if op in (0xC1, 0xD1, 0xE1, 0xF1, 0xC5, 0xD5, 0xE5, 0xF5):
        hi,lo = ("bc","de","hl","af")[(op >> 4) & 3]
        if op & 4:
            return commit(f"porttool_z80_push(s,bus,write8,(s->{hi} << 8) | s->{lo});", 11)
        return commit("{uint16_t item=porttool_z80_pop(s,bus,read8); "
                      f"s->{hi}=(uint8_t)(item>>8); s->{lo}=(uint8_t)item;}}", 10)
    if op == 0xC3 or op >= 0xC0 and op & 7 == 2:
        if op == 0xC3:
            return commit(f"s->wz = 0x{target():04x};", 10, target())
        cond = _CONDITIONS[(op >> 3) & 7]
        return f"s->cycles += 10; s->wz=0x{target():04x}; s->pc = ({cond}) ? s->wz : 0x{fall:04x}; break;"
    if op == 0xE9:
        return "s->cycles += 4; s->pc = (s->h<<8) | s->l; break;"
    if op == 0xCD or op >= 0xC0 and op & 7 == 4:
        push=f"porttool_z80_push(s,bus,write8,0x{fall:04x}); s->wz=0x{target():04x};"
        if op == 0xCD:
            return commit(push, 17, target())
        cond = _CONDITIONS[(op >> 3) & 7]
        return (f"if ({cond}) {{{push} s->cycles += 17; s->pc = 0x{target():04x};}} "
                f"else {{s->wz=0x{target():04x}; s->cycles += 10; s->pc = 0x{fall:04x};}} break;")
    if op == 0xC9 or op >= 0xC0 and op & 7 == 0:
        pop="s->pc = porttool_z80_pop(s,bus,read8); s->wz=s->pc;"
        if op == 0xC9:
            return pop + " s->cycles += 10; break;"
        cond=_CONDITIONS[(op >> 3) & 7]
        return (f"if ({cond}) {{{pop} s->cycles += 11;}} "
                f"else {{s->cycles += 5; s->pc = 0x{fall:04x};}} break;")
    if op >= 0xC0 and op & 7 == 7:
        return commit(f"porttool_z80_push(s,bus,write8,0x{fall:04x}); s->wz=0x{op&0x38:04x};", 11, op & 0x38)
    if op in (0x18, 0x10, 0x20, 0x28, 0x30, 0x38):
        relative = (fall + int.from_bytes(data[1:2], "little", signed=True)) & 0xFFFF
        if op == 0x18:
            return commit(f"s->wz=0x{relative:04x};", 12, relative)
        cond = {0x10:"--s->b != 0", 0x20:"!(s->f & 0x40)", 0x28:"s->f & 0x40",
                0x30:"!(s->f & 1)", 0x38:"s->f & 1"}[op]
        extra = 1 if op == 0x10 else 0
        return (f"if ({cond}) {{s->pc = s->wz = 0x{relative:04x}; s->cycles += {12 + extra};}} "
                f"else {{s->pc = 0x{fall:04x}; s->cycles += {7 + extra};}} break;")
    if op in (0xDD,0xFD):
        index="ix" if op==0xDD else "iy"
        sub=data[1]
        if sub in (0x21,0x22,0x2A):
            address=data[2] | (data[3]<<8)
            upper=(address+1)&0xffff
            if sub==0x21:
                return commit(f"s->{index}=0x{address:04x};",14)
            if sub==0x22:
                return commit(f"write8(bus,0x{address:04x},(uint8_t)s->{index}); "
                              f"write8(bus,0x{upper:04x},(uint8_t)(s->{index}>>8)); s->wz=0x{upper:04x};",20)
            return commit(f"{{uint8_t lo=read8(bus,0x{address:04x}); "
                          f"s->{index}=(read8(bus,0x{upper:04x})<<8)|lo; s->wz=0x{upper:04x};}}",20)
        if sub in (0x23,0x2B):
            return commit(f"{'++' if sub==0x23 else '--'}s->{index};",10)
        if sub in (0x09,0x19,0x29,0x39):
            source={0x09:"(s->b<<8)|s->c",0x19:"(s->d<<8)|s->e",0x29:f"s->{index}",0x39:"s->sp"}[sub]
            return commit(f"{{unsigned n={source}; unsigned old=s->{index}; unsigned sum=old+n; "
                          f"s->{index}=(uint16_t)sum; s->wz=(uint16_t)(old+1); s->f=(s->f&0xc4)|((sum>>8)&0x28)|"
                          "(((old^n^sum)&0x1000)?0x10:0)|(sum>65535);}",15)
        if sub==0xE1:
            return commit(f"s->{index}=porttool_z80_pop(s,bus,read8);",14)
        if sub==0xE5:
            return commit(f"porttool_z80_push(s,bus,write8,s->{index});",15)
        if sub==0xE9:
            return f"s->cycles += 8; s->pc=s->{index}; break;"
        if sub==0xF9:
            return commit(f"s->sp=s->{index};",10)
        if sub in (0x24,0x25,0x26,0x2c,0x2d,0x2e):
            lower=(sub>>3)&1
            half=f"(uint8_t)(s->{index}>>{0 if lower else 8})"
            expr=f"porttool_z80_incdec(s,{half},{sub&1})" if (sub&7)!=6 else str(data[2])
            keep,shift=(0xff00,0) if lower else (0x00ff,8)
            return commit(f"s->{index}=(s->{index}&0x{keep:04x})|(({expr})<<{shift});",11 if (sub&7)==6 else 8)
        if 0x80<=sub<=0xbf and sub&7 in (4,5):
            operation=(sub>>3)&7
            arg=f"(uint8_t)(s->{index}>>{8 if sub&7 == 4 else 0})"
            if operation<=1:
                return commit(f"porttool_z80_add(s,{arg},{operation});",8)
            if operation in (2,3,7):
                return commit(f"porttool_z80_subtract(s,{arg},{int(operation==3)},{int(operation==7)});",8)
            return commit(f"porttool_z80_logic(s,{arg},{operation-4});",8)
        if 0x40<=sub<=0x7f:
            y,z=(sub>>3)&7,sub&7
            if 6 not in (y,z) and (y in (4,5) or z in (4,5)):
                val=f"(uint8_t)(s->{index}>>{8 if z==4 else 0})" if z in (4,5) else f"s->{registers[z]}"
                if y in (4,5):
                    keep,shift=(0xff00,0) if y==5 else (0x00ff,8)
                    return commit(f"s->{index}=(s->{index}&0x{keep:04x})|(({val})<<{shift});",8)
                return commit(f"s->{registers[y]}={val};",8)
        if len(data)>=3:
            disp=int.from_bytes(data[2:3],"little",signed=True)
            addr=f"(uint16_t)(s->{index}+({disp}))"
            if sub in (0x34,0x35):
                return commit(f"s->wz={addr}; write8(bus,s->wz,porttool_z80_incdec(s,read8(bus,s->wz),{sub&1}));",23)
            if 0x80<=sub<=0xbf and sub&7==6:
                operation=(sub>>3)&7
                arg="read8(bus,s->wz)"
                if operation<=1:
                    arithmetic=f"porttool_z80_add(s,{arg},{operation});"
                elif operation in (2,3,7):
                    arithmetic=f"porttool_z80_subtract(s,{arg},{int(operation==3)},{int(operation==7)});"
                else:
                    arithmetic=f"porttool_z80_logic(s,{arg},{operation-4});"
                return commit(f"s->wz={addr}; {arithmetic}",19)
            if sub==0x36:
                return commit(f"s->wz={addr}; write8(bus,s->wz,0x{data[3]:02x});",19)
            if sub==0xCB and data[3]&7==6:
                x,bit=data[3]>>6,(data[3]>>3)&7
                if x==1:
                    return commit(f"{{uint16_t address={addr}; s->wz=address; porttool_z80_cb_test(s,read8(bus,address),{bit});"
                                  " s->f=(s->f&0xd7)|((address>>8)&0x28);}",20)
                if x==0 and bit==6:
                    return None
                expr=(f"porttool_z80_cb_rotate(s,byte,{bit})" if x==0 else
                      f"byte {'|' if x==3 else '& ~'} 0x{1<<bit:02x}")
                return commit(f"{{uint16_t address={addr}; s->wz=address; uint8_t byte=read8(bus,address);"
                              f" write8(bus,address,{expr});}}",23)
            if 0x46<=sub<=0x7E and sub&7==6 and sub!=0x76:
                reg=registers[(sub>>3)&7]
                return commit(f"s->wz={addr}; s->{reg}=read8(bus,s->wz);",19)
            if 0x70<=sub<=0x77 and sub!=0x76:
                return commit(f"s->wz={addr}; write8(bus,s->wz,s->{registers[sub&7]});",19)
    if op == 0xED and data[1] in (0xA0,0xA8,0xB0,0xB8):
        sub=data[1]
        perform=f"porttool_z80_copy_byte(s,bus,read8,write8,{int(bool(sub&8))})"
        if sub & 0x10:
            return (f"if ({perform}) {{s->f = (s->f & 0xd7) | 0x{(pc>>8)&0x28:02x};"
                    f" s->cycles += 21; s->pc = 0x{pc:04x};}} "
                    f"else {{s->cycles += 16; s->pc = 0x{fall:04x};}} break;")
        return commit(f"(void){perform};",16)
    if op==0xED and data[1]==0x4F:  # LD R,A; writing R replaces the fetched value.
        return commit("s->r=s->a;",9)
    if op==0xED and data[1]==0x5F:  # LD A,R; P/V reflects IFF2, not parity.
        return commit("s->a=s->r; s->f=(s->f&1)|(s->a&0xa8)|(s->a==0?0x40:0)|((s->iff&2)?4:0);",9)
    if op==0xED and data[1]==0xA1:  # CPI; the adjusted subtraction supplies X/Y.
        return commit("{uint16_t address=(s->h<<8)|s->l,count=(s->b<<8)|s->c;"
                      " uint8_t value=read8(bus,address),diff=(uint8_t)(s->a-value);"
                      " unsigned half=((s->a^value^diff)&0x10)!=0;"
                      " uint8_t adjusted=(uint8_t)(diff-half);"
                      " ++address; --count; ++s->wz;"
                      " s->h=(uint8_t)(address>>8); s->l=(uint8_t)address;"
                      " s->b=(uint8_t)(count>>8); s->c=(uint8_t)count;"
                      " s->f=(s->f&1)|(diff&0x80)|(diff==0?0x40:0)|(half?0x10:0)"
                      "|(adjusted&8)|((adjusted&2)<<4)|(count?4:0)|2;}",16)
    if op==0xED and data[1]==0x44:
        return commit("{uint8_t value=s->a; s->a=0; porttool_z80_subtract(s,value,0,0);}",8)
    if op == 0xED and data[1] in (0x46, 0x56, 0x5E):
        return commit(f"s->interrupt_mode = { {0x46:0, 0x56:1, 0x5E:2}[data[1]] };", 8)
    return None


def _q_mask(instruction):
    # Q's X/Y mask after flagless operations is retained; arithmetic, rotate,
    # BIT and block moves mark F as recalculated. Only emitted forms matter.
    op=instruction[0]
    if (op in (0x07,0x0F,0x17,0x1F,0x27,0x2F,0x37,0x3F,0x09,0x19,0x29,0x39,
               0xC6,0xCE,0xD6,0xDE,0xE6,0xEE,0xF6,0xFE)
            or op<0x40 and op&7 in (4,5) or 0x80<=op<=0xBF):
        return 0
    if op==0xCB and instruction[1]<0x80:
        return 0
    if op==0xED and (instruction[1]&0xc7==0x42 or instruction[1] in (0x44,0x5F,0x67,0x6F,0xA0,0xA1,0xA8,0xB0,0xB8)):
        return 0
    if op in (0xDD,0xFD) and (instruction[1] in (0x09,0x19,0x29,0x39,0x24,0x25,0x2c,0x2d,0x34,0x35)
                             or 0x80<=instruction[1]<=0xbf and instruction[1]&7 in (4,5,6)
                             or instruction[1]==0xCB and instruction[3]<0x80):
        return 0
    return 0x28


_RUN_HEADER = """int {name}(PortToolZ80 *s, unsigned budget, void *bus,
                   PortToolZ80Read read8, PortToolZ80Write write8) {{
    (void)read8; (void)write8; (void)bus; (void)porttool_z80_szp;
    (void)porttool_z80_incdec; (void)porttool_z80_add; (void)porttool_z80_subtract;
    (void)porttool_z80_swap; (void)porttool_z80_push; (void)porttool_z80_pop;
    (void)porttool_z80_logic; (void)porttool_z80_rotate_a; (void)porttool_z80_hl_alu;
    (void)porttool_z80_copy_byte; (void)porttool_z80_cb_rotate; (void)porttool_z80_cb_test;
    (void)porttool_z80_daa; (void)porttool_z80_nibbles;
    for (;;) {{
        if (s->halted) return PORTTOOL_Z80_HALT_NEEDS_INTERRUPT;
        if (budget == 0) return PORTTOOL_Z80_BUDGET;
        --budget;
"""


_BOARD_PAGE_BYTES = 256


def _paged_board_source(prefix, cases):
    # Each board CPU still executes per-address C. Limiting native/Wasm
    # function size keeps tiered compilers from optimizing one giant block.
    pages={}
    for pc, code in cases:
        pages.setdefault(pc//_BOARD_PAGE_BYTES,[]).append(code)
    base=_ABI_BODY.split("int porttool_z80_run(",1)[0]
    base=base.replace("int porttool_z80_interrupt(",f"int {prefix}_interrupt(")
    lines=['#include "z80-board.h"\n',base,
           "#if defined(_MSC_VER)\n#define PORTTOOL_NOINLINE __declspec(noinline)\n"
           "#elif defined(__GNUC__)\n#define PORTTOOL_NOINLINE __attribute__((noinline))\n"
           "#else\n#define PORTTOOL_NOINLINE\n#endif\n"]
    for page, source in pages.items():
        lines.append(f"static PORTTOOL_NOINLINE int porttool_page_{page:02x}(PortToolZ80 *s, void *bus, "
                     "PortToolZ80Read read8, PortToolZ80Write write8) {\n"
                     "    (void)bus; (void)read8; (void)write8;\n    switch (s->pc) {\n")
        lines.extend(source)
        lines.append("    default: return PORTTOOL_Z80_UNSUPPORTED;\n    }\n    return 0;\n}\n")
    lines.append(_RUN_HEADER.format(name=prefix+"_run"))
    lines.append("        int result;\n        switch (s->pc >> 8) {\n")
    for page in pages:
        lines.append(f"        case 0x{page:02x}: result=porttool_page_{page:02x}(s,bus,read8,write8); break;\n")
    lines.append("        default: return PORTTOOL_Z80_UNSUPPORTED;\n        }\n"
                 "        if (result) return result;\n        if (s->ei_delay) --s->ei_delay;\n    }\n}\n")
    return lines

def emit_z80(directory: Path, cpu: str, entries: list[int], output: Path,
             *, index_halves: bool = False, word_tables: list[tuple[int,int]] | None = None,
             halt_resumes: list[int] | None = None,
             board_prefix: str | None = None, expected_sha256: str | None = None) -> dict:
    if board_prefix is not None and not re.fullmatch(r"porttool_board_[a-z][a-z0-9_]{0,15}", board_prefix):
        raise ValueError("Invalid Z80 board symbol prefix")
    flow = inspect_z80(directory, cpu, entries, index_halves=index_halves, word_tables=word_tables, halt_resumes=halt_resumes)
    memory = (directory / f"cpu-{cpu}.bin").read_bytes()
    if hashlib.sha256(memory).hexdigest() != flow["image_sha256"]:
        raise ValueError("Verified CPU image changed during C emission")
    if expected_sha256 is not None and flow["image_sha256"] != expected_sha256:
        raise ValueError(f"CPU {cpu} does not match the board recipe revision")
    cases = []
    stops = []
    translated = 0
    for node in flow["instructions"]:
        pc, size = node["address"], node["size"]
        instruction = bytes(memory[(pc + offset) & 0xFFFF] for offset in range(size))
        code = _body(pc, instruction)
        if code is None:
            stops.append(pc)
        else:
            if " break;" in code:
                code=code.replace(" break;",f" s->q_mask = 0x{_q_mask(instruction):02x}; break;")
            # In DD/FD CB forms only the two prefixes use M1 fetches.
            fetches=2 if instruction[0] in (0xCB,0xDD,0xED,0xFD) else 1
            cases.append((pc,f"        case 0x{pc:04x}: porttool_z80_m1(s,{fetches}); {code}\n"))
            translated += 1
    if not translated:
        raise ValueError("None of the reachable instructions match the reviewed Z80 startup subset")
    if board_prefix is None:
        lines = [_ABI_TYPES + _ABI_BODY, *(source for _,source in cases),
                 "        default: return PORTTOOL_Z80_UNSUPPORTED;\n        }\n"
                 "        if (s->ei_delay) --s->ei_delay;\n    }\n}\n"]
    else:
        lines = _paged_board_source(board_prefix,cases)
    with output.open("x", encoding="utf-8", newline="\n") as f:
        f.write("".join(lines))
    return {"schema":"porttool.arcade-z80-startup-c/1", "cpu":cpu,
            "source_sha256":flow["image_sha256"], "index_halves":index_halves,"translated_sites":translated,
            "dispatch_page_bytes":_BOARD_PAGE_BYTES if board_prefix else None,
            "reviewed_tables":flow["reviewed_tables"], "reviewed_halt_resumes":flow["reviewed_halt_resumes"], "unsupported_sites":stops, "unresolved_flow":flow["unresolved"],
            "complete":False, "compiled":False, "gameplay_verified":False}

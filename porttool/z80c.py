"""Offline C emission for a reviewed Z80 startup subset, with explicit stops."""
from __future__ import annotations

import hashlib
from pathlib import Path

from .z80 import inspect_z80

_ABI = """/* Offline Z80 startup subset. No opcode dispatch or CPU interpreter. */
#include <stdint.h>
typedef struct {
    uint16_t pc, sp;
    uint8_t a, f, b, c, d, e, h, l, interrupt_mode, iff;
    uint64_t cycles;
} PortToolZ80;
typedef uint8_t (*PortToolZ80Read)(void *, uint16_t);
typedef void (*PortToolZ80Write)(void *, uint16_t, uint8_t);
enum { PORTTOOL_Z80_UNSUPPORTED = 1, PORTTOOL_Z80_BUDGET = 2,
       PORTTOOL_Z80_HALT_NEEDS_INTERRUPT = 3 };
static inline uint8_t porttool_z80_szp(uint8_t v) {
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
int porttool_z80_run(PortToolZ80 *s, unsigned budget, void *bus,
                     PortToolZ80Read read8, PortToolZ80Write write8) {
    (void)read8; (void)write8; (void)bus; (void)porttool_z80_szp;
    (void)porttool_z80_incdec; (void)porttool_z80_add; (void)porttool_z80_subtract;
    for (;;) {
        if (budget == 0) return PORTTOOL_Z80_BUDGET;
        --budget;
        switch (s->pc) {
"""


def _body(pc, data):
    op = data[0]
    fall = (pc + len(data)) & 0xFFFF
    def commit(code, cycles, target=fall):
        return f"{code} s->cycles += {cycles}; s->pc = 0x{target:04x}; break;"

    def target():
        return data[1] | (data[2] << 8)

    if op == 0x00:
        return commit("", 4)
    if op == 0x76:
        return (f"s->cycles += 4; s->pc = 0x{fall:04x}; "
                "return PORTTOOL_Z80_HALT_NEEDS_INTERRUPT;")
    if op in (0x01, 0x11, 0x21, 0x31):
        if op == 0x31:
            return commit(f"s->sp = 0x{target():04x};", 10)
        hi, lo = {0x01:"bc", 0x11:"de", 0x21:"hl"}[op]
        return commit(f"s->{hi} = 0x{data[2]:02x}; s->{lo} = 0x{data[1]:02x};", 10)
    if op in (0x03, 0x13, 0x23, 0x33):
        if op == 0x33:
            return commit("++s->sp;", 6)
        hi, lo = {0x03:"bc", 0x13:"de", 0x23:"hl"}[op]
        return commit(f"if (++s->{lo} == 0) ++s->{hi};", 6)
    if op in (0x0A, 0x1A, 0x7E):
        hi, lo = {0x0A:"bc", 0x1A:"de", 0x7E:"hl"}[op]
        return commit(f"s->a = read8(bus, (s->{hi} << 8) | s->{lo});", 7)
    if op in (0x02, 0x12, 0x77):
        hi, lo = {0x02:"bc", 0x12:"de", 0x77:"hl"}[op]
        return commit(f"write8(bus, (s->{hi} << 8) | s->{lo}, s->a);", 7)
    if op == 0x32:
        return commit(f"write8(bus, 0x{target():04x}, s->a);", 13)
    if op == 0x3A:
        return commit(f"s->a = read8(bus, 0x{target():04x});", 13)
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
    if op == 0xF3:
        return commit("s->iff = 0;", 4)
    if op in (0xAF, 0xA7, 0xB7):
        logic = {0xAF:"s->a = 0; s->f = 0x44;",
                 0xA7:"s->f = porttool_z80_szp(s->a) | 0x10;",
                 0xB7:"s->f = porttool_z80_szp(s->a);"}[op]
        return commit(logic, 4)
    if op == 0xC3:
        return commit("", 10, target())
    if op in (0x18, 0x10, 0x20, 0x28, 0x30, 0x38):
        relative = (fall + int.from_bytes(data[1:2], "little", signed=True)) & 0xFFFF
        if op == 0x18:
            return commit("", 12, relative)
        cond = {0x10:"--s->b != 0", 0x20:"!(s->f & 0x40)", 0x28:"s->f & 0x40",
                0x30:"!(s->f & 1)", 0x38:"s->f & 1"}[op]
        extra = 1 if op == 0x10 else 0
        return (f"if ({cond}) {{s->pc = 0x{relative:04x}; s->cycles += {12 + extra};}} "
                f"else {{s->pc = 0x{fall:04x}; s->cycles += {7 + extra};}} break;")
    if op == 0xED and data[1] in (0x46, 0x56, 0x5E):
        return commit(f"s->interrupt_mode = { {0x46:0, 0x56:1, 0x5E:2}[data[1]] };", 8)
    return None


def emit_z80(directory: Path, cpu: str, entries: list[int], output: Path) -> dict:
    flow = inspect_z80(directory, cpu, entries)
    memory = (directory / f"cpu-{cpu}.bin").read_bytes()
    if hashlib.sha256(memory).hexdigest() != flow["image_sha256"]:
        raise ValueError("Verified CPU image changed during C emission")
    lines = [_ABI]
    stops = []
    translated = 0
    for node in flow["instructions"]:
        pc, size = node["address"], node["size"]
        instruction = bytes(memory[(pc + offset) & 0xFFFF] for offset in range(size))
        code = _body(pc, instruction)
        if code is None:
            stops.append(pc)
        else:
            lines.append(f"        case 0x{pc:04x}: {code}\n")
            translated += 1
    if not translated:
        raise ValueError("None of the reachable instructions match the reviewed Z80 startup subset")
    lines.append("        default: return PORTTOOL_Z80_UNSUPPORTED;\n        }\n    }\n}\n")
    with output.open("x", encoding="utf-8", newline="\n") as f:
        f.write("".join(lines))
    return {"schema":"porttool.arcade-z80-startup-c/1", "cpu":cpu,
            "source_sha256":flow["image_sha256"], "translated_sites":translated,
            "unsupported_sites":stops, "unresolved_flow":flow["unresolved"],
            "complete":False, "compiled":False, "gameplay_verified":False}

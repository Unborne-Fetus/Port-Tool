from pathlib import Path
from tempfile import TemporaryDirectory
import struct
import unittest

from porttool.analysis import analyze, capabilities
from porttool.formats import FormatError, probe

def gb(flag):
    data = bytearray(0x8000)
    data[0x104:0x10c] = bytes.fromhex("ceed6666cc0d000b")
    data[0x130:0x134] = bytes.fromhex("bbbb333e")
    data[0x143] = flag
    data[0x14d] = (-sum(data[0x134:0x14d])-25) & 255
    return data

def both(n):
    return struct.pack("<I", n) + struct.pack(">I", n)

def record(name, lba, size, directory=False):
    r = bytearray(33 + len(name) + (len(name) % 2 == 0))
    r[0], r[2:10], r[10:18], r[25], r[32], r[33:33 + len(name)] = (
        len(r), both(lba), both(size), 2 if directory else 0, len(name), name)
    return r

def iso(boot=None, psp=False):
    s = 2048
    b = bytearray(s * 24)
    b[16*s:16*s+7], b[16*s+128:16*s+132] = b"\x01CD001\x01", b"\0\x08\x08\0"
    root = record(b"\0", 20, s, True)
    b[16*s+156:16*s+156+len(root)] = root
    entries = b""
    if boot:
        entries += record(b"SYSTEM.CNF;1", 21, len(boot))
        b[21*s:21*s+len(boot)] = boot
    if psp:
        entries += bytes(record(b"PSP_GAME", 22, s, True) + record(b"UMD_DATA.BIN;1", 23, 4))
        p = record(b"PARAM.SFO;1", 23, 4)
        b[22*s:22*s+len(p)] = p
    b[20*s:20*s+len(entries)] = entries
    return b

def raw(cooked, mode=1):
    off = 16 if mode == 1 else 24
    b = bytearray(len(cooked) // 2048 * 2352)
    for i in range(len(cooked) // 2048):
        p = i * 2352
        b[p:p+12] = b"\0" + b"\xff"*10 + b"\0"
        b[p+15] = mode
        b[p+off:p+off+2048] = cooked[i*2048:(i+1)*2048]
    return b

class RetroPlatformTests(unittest.TestCase):
    def test_original_scope_preserved_and_new_systems_are_honest(self):
        rows = capabilities()["retro_platforms"]
        self.assertEqual(len(rows),len({r['id'] for r in rows}))
        self.assertTrue({
            "gb","gbc","gba","nds","snes","sms","game-gear","genesis","sega-cd","sega-32x",
            "saturn","dreamcast","ps1","ps2","psp","pce","neogeo"}.issubset({r['id'] for r in rows}))
        self.assertTrue(all(not r["gameplay_verified"] for r in rows))
        new={r['id']:r for r in rows if 'year' in r}
        self.assertEqual(len(new),19)
        self.assertTrue(all(r['year']<=2006 for r in new.values()))
        self.assertFalse(any('xbox' in key for key in new))
        self.assertEqual(new['ps3']['stage'],'analysis')
        self.assertFalse(new['ps3']['player_available'])
        self.assertEqual(new['odyssey']['stage'],'unavailable')

    def test_cartridge_evidence_not_extension(self):
        with TemporaryDirectory() as d:
            p = Path(d) / "misleading.psp"
            for k, b in (("gb",gb(0)),("gbc",gb(0xc0))):
                p.write_bytes(b)
                self.assertEqual(analyze(p)["retro_platform"]["id"], k)
            b[0x147] ^= 1
            p.write_bytes(b)
            with self.assertRaises(FormatError):
                probe(p)
            for reg, k in ((0x4c,"sms"),(0x6c,"game-gear")):
                b = bytearray(0x8000)
                b[0x7ff0:0x7ff8] = b"TMR SEGA"
                b[-1] = reg
                p.write_bytes(b)
                self.assertEqual(probe(p).platform,k)
            b = bytearray(0x8000)
            b[0x100:0x108] = b"SEGA 32X"
            p.write_bytes(b)
            self.assertEqual(probe(p).format,"sega-32x-rom")

    def test_optical_evidence_cooked_and_raw(self):
        with TemporaryDirectory() as d:
            p = Path(d) / "disc.dat"
            for tag, k in ((b"SEGADISCSYSTEM  ", "sega-cd"),(b"SEGA SEGASATURN ", "saturn"),
                           (b"SEGA SEGAKATANA ", "dreamcast")):
                b = bytearray(2048*18)
                b[:16] = tag
                for x in (b, raw(b), raw(b, 2)):
                    p.write_bytes(x)
                    self.assertEqual(probe(p).platform,k)
            for k,b in (("ps1",iso(b"BOOT = cdrom:\\TEST.EXE;1\r\n")),
                        ("ps2",iso(b"BOOT2 = cdrom0:\\DEMO.ELF;1\n")),("psp",iso(psp=True))):
                for x in (b, raw(b), raw(b,2)):
                    p.write_bytes(x)
                    self.assertEqual(probe(p).platform,k)
            for b in (iso(), iso(b"BOOT2 = NotADisc\n"),
                      iso(b"BOOT2 = cdrom0:\\T;1\n",psp=True), b"SEGA SEGASATURN "):
                p.write_bytes(b)
                self.assertEqual(probe(p).format,"unknown")

    def test_sony_typed_not_generic_elf(self):
        with TemporaryDirectory() as d:
            p = Path(d) / "game.bin"
            b = bytearray(2052)
            b[:8] = b"PS-X EXE"
            struct.pack_into("<4I", b, 16, 0x80010000,0,0x80010000,4)
            p.write_bytes(b)
            im = probe(p)
            self.assertEqual((im.platform,im.entry,im.segments[0].offset),("ps1",0x80010000,2048))
            self.assertFalse(analyze(p)["retro_platform"]["gameplay_verified"])
            self.assertEqual(im.architecture,"mips-r3000a")
            self.assertTrue(any(x["id"]=="recovery-backend" for x in analyze(p)["blockers"]))

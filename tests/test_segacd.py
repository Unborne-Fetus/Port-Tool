"""Sega CD synthetic format fixtures; no BIOS or commercial data."""
from hashlib import sha256
import json
import os
import shutil
from pathlib import Path
import struct
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from porttool.segacd import SegaCDError, inspect_segacd, extract_segacd

# Main writes a word; sub reads, adds 2, and writes a response. Both loop.
MAIN=bytes.fromhex("700c33c00000300060f6")
SUB=bytes.fromhex("303900003000548033c00000300260f0")


def fixture():
    image=bytearray(16*2048)
    image[:16]=b"SEGADISCSYSTEM  "
    struct.pack_into(">8I",image,0x30,0x800,len(MAIN),0,0,0x1000,len(SUB),0,0)
    image[0x800:0x800+len(MAIN)]=MAIN
    image[0x1000:0x1000+len(SUB)]=SUB
    return image


def raw_mode1(image):
    data=bytearray()
    for i in range(0,len(image),2048):
        frame=i//2048
        msf=bytes([0,2,(frame//10)*16+frame%10,1])
        data+=b"\x00"+b"\xff"*10+b"\x00"+msf+image[i:i+2048]+bytes(288)
    return data


class SegaCDBootTest(unittest.TestCase):
    def setUp(self):
        d=TemporaryDirectory();self.addCleanup(d.cleanup);self.root=Path(d.name)
    def path(self,name,body):
        dest=self.root/name;dest.write_bytes(body);return dest

    def test_cooked_and_raw_have_equivalent_boot_ranges(self):
        bin_=fixture()
        cooked=inspect_segacd(self.path("test.iso",bin_))
        raw=inspect_segacd(self.path("test.bin",raw_mode1(bin_)))
        self.assertEqual(cooked["records"],raw["records"])
        self.assertEqual(cooked["boot_sha256"],raw["boot_sha256"])
        self.assertEqual(cooked["first_track_sectors"],16)
        self.assertEqual([m["logical_offset"] for m in raw["records"]],[0x800,0x1000])
        self.assertFalse(cooked["stages"]["compiled"])

    def test_cue_excludes_same_file_audio_and_does_not_open_other_files(self):
        self.path("mixed.bin",raw_mode1(fixture())+bytes(2352*3))
        cue=self.path("mixed.cue",b'''FILE "mixed.bin" BINARY
  TRACK 01 MODE1/2352
    INDEX 01 00:00:00
  TRACK 02 AUDIO
    INDEX 00 00:00:16
    INDEX 01 00:00:17
FILE "not-present.bin" BINARY
  TRACK 03 AUDIO
    INDEX 01 00:00:00
''')
        self.assertEqual(inspect_segacd(cue)["first_track_sectors"],16)

    def test_cue_cannot_cross_into_audio_for_short_data_track(self):
        self.path("mixed.bin",raw_mode1(fixture())+bytes(2352*3))
        cue=self.path("short.cue",b'''FILE "mixed.bin" BINARY
TRACK 01 MODE1/2352
INDEX 01 00:00:00
TRACK 02 AUDIO
INDEX 00 00:00:15
INDEX 01 00:00:17
''')
        with self.assertRaisesRegex(SegaCDError,"shorter"):
            inspect_segacd(cue)

    def test_invalid_sector_or_program_span_refused(self):
        raw=raw_mode1(fixture())
        raw[2352*3+14]=4
        with self.assertRaisesRegex(SegaCDError,"Mode 1 sector"):
            inspect_segacd(self.path("bad.bin",raw))
        body=fixture()
        struct.pack_into(">I",body,0x40,0x800)
        with self.assertRaisesRegex(SegaCDError,"overlap"):
            inspect_segacd(self.path("overlap.iso",body))
        struct.pack_into(">II",body,0x40,0x7800,0x900)
        with self.assertRaisesRegex(SegaCDError,"bounded"):
            inspect_segacd(self.path("out-of-window.iso",body))
        with self.assertRaisesRegex(SegaCDError,"truncated sector"):
            inspect_segacd(self.path("broken.iso",fixture()+b"\0"))

    def test_relative_traversal_and_local_symlink_refused(self):
        for name in ("../parent.bin","/absolute.bin","C:\\private.bin","NUL.bin"):
            cue=self.path("unsafe.cue",f'FILE "{name}" BINARY\nTRACK 01 MODE1/2048\nINDEX 01 00:00:00\n'.encode())
            with self.subTest(name=name),self.assertRaises(SegaCDError):
                inspect_segacd(cue)
        dest=self.root/"alias.bin"
        try:
            dest.symlink_to(self.path("real.bin",fixture()))
        except OSError:
            self.skipTest("Symlink creation unavailable")
        cue=self.path("unsafe.cue",b'FILE "alias.bin" BINARY\nTRACK 01 MODE1/2048\nINDEX 01 00:00:00\n')
        with self.assertRaisesRegex(SegaCDError,"link"):
            inspect_segacd(cue)

    def test_extraction_requires_reviewed_hash_and_never_overwrites(self):
        contents=fixture();iso=self.path("test.iso",contents);out=self.root/"out"
        with self.assertRaisesRegex(SegaCDError,"changed"):
            extract_segacd(iso,out,"f"*64)
        self.assertFalse(out.exists())
        plan=extract_segacd(iso,out,sha256(contents).hexdigest())
        self.assertEqual((out/"ip.bin").read_bytes(),MAIN)
        self.assertEqual((out/"sp.bin").read_bytes(),SUB)
        self.assertEqual(json.loads((out/"boot-plan.json").read_text()),plan)
        self.assertFalse(plan["stages"]["gameplay_verified"])
        with self.assertRaisesRegex(SegaCDError,"new extraction"):
            extract_segacd(iso,out,sha256(contents).hexdigest())

    def test_actual_cli_builds_review_and_extracts_dual_program_records(self):
        iso=self.path("test.iso",fixture());out=self.root/"reviewed"
        def cli(*args):
            return subprocess.run([sys.executable,"-m","porttool","segacd-boot",str(iso),*map(str,args)],
                check=True,text=True,capture_output=True)
        plan=json.loads(cli().stdout)
        cli("--output",out,"--sha256",plan["boot_sha256"])
        self.assertEqual([(out/n).read_bytes() for n in ("ip.bin","sp.bin")],[MAIN,SUB])

    @unittest.skipUnless(os.getenv("PORTTOOL_M68K_STEP") and os.getenv("PORTTOOL_M68K_RUNTIME")
                         and shutil.which("cc"),"requires a verified local native MC68000 compiler/runtime")
    def test_both_extracted_programs_use_compiled_cpu_steps(self):
        src=self.path("test.iso",fixture());dock=self.root/"boot"
        extract_segacd(src,dock,inspect_segacd(src)["boot_sha256"])
        tool=Path(os.environ["PORTTOOL_M68K_STEP"])
        runtime=Path(os.environ["PORTTOOL_M68K_RUNTIME"])
        generated=[]
        for name,base,expected in (("ip","0x1000",3),("sp","0x2000",4)):
            out=self.root/(name+"-compiled");out.mkdir()
            run=subprocess.run([tool,dock/(name+".bin"),out,name,base,base],text=True,
                capture_output=True,check=True)
            self.assertIn(f"native={expected} illegal=0 unsupported=0",run.stdout)
            generated.extend(sorted(out.glob("*.c")))
        exe=self.root/"native-cpu-pair"
        subprocess.run(["cc","-std=c11","-O2","-I",str(runtime),"-I",str(self.root/"ip-compiled"),
            "-I",str(self.root/"sp-compiled"),str(runtime/"m68k_step.c"),
            str(Path(__file__).with_name("segacd_cpu_pair_test.c")),*map(str,generated),"-o",str(exe)],
            check=True,capture_output=True,text=True)
        proof=subprocess.run([exe,dock/"ip.bin",dock/"sp.bin"],check=True,capture_output=True,text=True)
        self.assertIn("main wrote 12; sub replied 14; modified instruction rejected",proof.stdout)


if __name__=="__main__":
    unittest.main()

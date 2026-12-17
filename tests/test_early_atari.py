import ctypes
import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from porttool.early_atari import cartridge
from porttool.mos6502 import compile_6502
from porttool.homebrew import recover,build
from atari_fixture import fixture


class AtariTests(unittest.TestCase):
    def test_file_bounds_headers_roots_and_opcode_rejection(self):
        for platform in ('atari2600','atari5200','atari7800'):
            raw,profile=fixture(platform)
            image,base,entry,read=cartridge(raw,platform,profile.get('entry'))
            self.assertEqual(read(entry),0x78)
            code,report=compile_6502(read,[entry],[])
            self.assertFalse(report['cpu_interpreter']);self.assertGreater(report['instructions'],20)
            for bad in (raw[:-1],raw+b'\0'):
                with self.assertRaises(ValueError):cartridge(bad,platform,profile.get('entry'))
        with self.assertRaisesRegex(ValueError,'entry'):cartridge(bytes(32768),'atari5200')
        for program in (b'\x02',b'\x6c\x00\x00',b'\x4c\x01\x00'):
            with self.assertRaises(ValueError):compile_6502(lambda a:program[a] if 0<=a<len(program) else (_ for _ in ()).throw(ValueError('bounds')),[0],[])
        program=bytes.fromhex('2c a9 00 ea 4c 03 80')
        reader=lambda a:program[a-0x8000] if 0x8000<=a<0x8007 else (_ for _ in ()).throw(ValueError('bounds'))
        with self.assertRaisesRegex(ValueError,'Overlapping'):compile_6502(reader,[0x8000,0x8001],[])
        code,_=compile_6502(reader,[0x8000,0x8001],[],[0x8001,0x8002])
        self.assertIn('case 32769:',code)

    @unittest.skipUnless(shutil.which('cc') or os.name=='nt','native compiler required')
    def test_nmos_binary_decimal_flags_and_stack_roundtrip(self):
        # Expected NMOS arithmetic results include flags that differ from
        # the later CMOS decimal behaviour. PHP/PLA also exercises the stack.
        cases=[(0,0,0,0,0,0,2),(127,1,0,0,0,128,192),(255,0,0,1,0,0,3),
               (128,1,1,1,0,127,65),(0,1,1,1,0,255,128),
               (9,1,0,0,1,16,0),(80,80,0,0,1,0,193),(153,1,0,0,1,0,129),
               (0,1,1,1,1,153,128),(0,0,1,1,1,0,3)]
        program=bytearray([0x78,0xa2,0xff,0x9a])
        for i,(a,b,sub,carry,decimal,value,flags) in enumerate(cases):
            program.extend([0xa9,a,0x38 if carry else 0x18,0xf8 if decimal else 0xd8,
                            0xe9 if sub else 0x69,b,0x85,0x80+i*2,0x08,0x68,0x85,0x81+i*2])
        loop=0xf000+len(program);program.extend([0x85,2,0x4c,loop&255,loop>>8])
        data=bytearray(4096);data[:len(program)]=program;data[-4:-2]=b'\x00\xf0'
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder);out=root/'out'
            path=root/'input';path.write_bytes(data)
            recover(path,out,hashlib.sha256(data).hexdigest(),{'platform':'atari2600'})
            c=out/'game.c';c.write_text(c.read_text()+'\nAPI unsigned pt_probe(unsigned a){return machine.ram[a&127];}\n')
            result=build(out,'library');lib=ctypes.CDLL(str(out/result['artifact']))
            try:
                lib.pt_init();self.assertEqual(lib.pt_step(0,0,0,0),1)
                for i,case in enumerate(cases):
                    with self.subTest(case=case):
                        self.assertEqual(lib.pt_probe(i*2),case[-2])
                        self.assertEqual(lib.pt_probe(i*2+1)&195,case[-1])
            finally:
                import _ctypes
                (_ctypes.FreeLibrary if os.name=='nt' else _ctypes.dlclose)(lib._handle)

    @unittest.skipUnless(shutil.which('cc') or os.name=='nt','native compiler required')
    def test_actual_guest_input_snapshot_and_windows_executable(self):
        for platform in ('atari2600','atari5200','atari7800'):
            with self.subTest(platform=platform),tempfile.TemporaryDirectory() as folder:
                root=Path(folder);data,profile=fixture(platform);source=root/'input';source.write_bytes(data);out=root/'port'
                recover(source,out,hashlib.sha256(data).hexdigest(),profile)
                result=build(out,'library')
                lib=ctypes.CDLL(str(out/result['artifact']))
                lib.pt_hash.restype=ctypes.c_uint32;lib.pt_save.restype=ctypes.c_void_p;lib.pt_error.restype=ctypes.c_char_p
                try:
                    self.assertEqual(lib.pt_init(),1)
                    def frames(buttons,count):
                        for _ in range(count):self.assertEqual(lib.pt_step(buttons,0,0,0),1,lib.pt_error())
                        return lib.pt_hash()
                    frames(0,4);initial=lib.pt_hash();size=lib.pt_state_size();state=ctypes.string_at(lib.pt_save(),size)
                    moved=frames(16,8);self.assertNotEqual(initial,moved)
                    goal=frames(16,80);self.assertNotEqual(goal,initial)
                    # The guest changes its marker's colour when it reaches
                    # the target. Check that result independently of motion.
                    import colorsys
                    r,g,b=colorsys.hsv_to_rgb(1/15,0.62,4/7)
                    expected=0xff000000|(int(b*255)<<16)|(int(g*255)<<8)|int(r*255)
                    lib.pt_pixels.restype=ctypes.POINTER(ctypes.c_uint32)
                    self.assertTrue(any(lib.pt_pixels()[i]==expected for i in range(lib.pt_width()*lib.pt_height())))
                    ctypes.memmove(lib.pt_save(),state,size);self.assertEqual(lib.pt_load(size),1);self.assertEqual(lib.pt_hash(),initial)
                    bad=bytearray(state);bad[8]^=1;ctypes.memmove(lib.pt_save(),bytes(bad),size);self.assertEqual(lib.pt_load(size),0)
                finally:
                    import _ctypes
                    (_ctypes.FreeLibrary if os.name=='nt' else _ctypes.dlclose)(lib._handle)
                if os.name=='nt':
                    result=build(out,'windows')
                    process=subprocess.run([str(out/result['artifact']),'--frames','100','--buttons','16','--fast'],capture_output=True,text=True,check=True,timeout=30)
                    self.assertIn('"frames":100',process.stdout.replace(' ',''))


if __name__=='__main__':unittest.main()

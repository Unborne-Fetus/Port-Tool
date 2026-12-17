import ctypes
import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from porttool.coleco import cartridge
from porttool.homebrew import recover,build
from coleco_fixture import fixture


class ColecoTests(unittest.TestCase):
    def test_checked_header_entry_and_bios_edge(self):
        data,profile=fixture();self.assertEqual(cartridge(data),0x8100)
        for bad in (data[1:],b'\0\0'+data[2:],data[:10]+b'\0\0'+data[12:]):
            with self.assertRaises(ValueError):cartridge(bad)
        data=data[:256]+b'\xcd\x00\x00'+data[259:]
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder);source=root/'input';source.write_bytes(data)
            with self.assertRaisesRegex(ValueError,'BIOS|roots'):recover(source,root/'out',hashlib.sha256(data).hexdigest(),profile)
            self.assertFalse((root/'out').exists())

    @unittest.skipUnless(shutil.which('cc') or os.name=='nt','native compiler required')
    def test_input_guest_goal_snapshot_and_native_player(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder);data,profile=fixture();source=root/'input';source.write_bytes(data);out=root/'port'
            report=recover(source,out,hashlib.sha256(data).hexdigest(),profile)
            self.assertFalse(report['gameplay_tested'])
            result=build(out,'library');lib=ctypes.CDLL(str(out/result['artifact']))
            lib.pt_hash.restype=ctypes.c_uint32;lib.pt_save.restype=ctypes.c_void_p;lib.pt_error.restype=ctypes.c_char_p
            lib.pt_pixels.restype=ctypes.POINTER(ctypes.c_uint32)
            try:
                lib.pt_init()
                def step(buttons=0):self.assertEqual(lib.pt_step(buttons,0,0,0),1,lib.pt_error())
                for _ in range(20):step()
                self.assertEqual(lib.pt_pixels()[96*256+16],0xff42c821)
                initial=lib.pt_hash();size=lib.pt_state_size();state=ctypes.string_at(lib.pt_save(),size)
                step(16);self.assertNotEqual(lib.pt_hash(),initial)
                for _ in range(10):step(16)
                self.assertEqual(lib.pt_pixels()[96*256+64],0xffcccccc)
                # Restoring after reinitialization must rebind host callbacks.
                lib.pt_init();ctypes.memmove(lib.pt_save(),state,size);self.assertEqual(lib.pt_load(size),1)
                self.assertEqual(lib.pt_hash(),initial);step(16)
            finally:
                import _ctypes
                (_ctypes.FreeLibrary if os.name=='nt' else _ctypes.dlclose)(lib._handle)
            result=build(out,'windows' if os.name=='nt' else 'headless')
            subprocess.run([str(out/result['artifact']),'--frames','100','--buttons','16','--fast'],check=True,capture_output=True,timeout=30)


if __name__=='__main__':unittest.main()

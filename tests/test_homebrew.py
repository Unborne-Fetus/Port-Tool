import ctypes
import hashlib
import json
import os
from pathlib import Path
import shutil
import struct
import tempfile
import unittest

from porttool.formats import probe
from porttool.homebrew import recover, build
from porttool.nds import crc16, load_nds
from porttool.static_callback import Translator
from portable_fixture import ds_game, homebrew_fixture


class HomebrewTests(unittest.TestCase):
    def test_embedded_input_sources_stay_out_of_site_packets(self):
        from porttool.exchange import check_text
        for content in ('/* PORTTOOL_PRIVATE_GAME_DATA */\nconst char image[]={1,2};','<!-- PORTTOOL_PRIVATE_GAME_DATA -->\n<html>'):
            with self.assertRaisesRegex(ValueError,'stay local'):check_text(content)
        self.assertEqual(check_text('int frame(void){return 0;}'),'int frame(void){return 0;}')
    def test_nds_both_processors_bounds_crc_and_content_detection(self):
        data=ds_game();cpus=load_nds(data)
        self.assertEqual([c['name'] for c in cpus],['arm9','arm7'])
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/'renamed.bin';path.write_bytes(data)
            image=probe(path);self.assertEqual((image.platform,len(image.segments)),('nds',2))
        for offset,value in ((0x15e,0),(0x24,0x02000001),(0x30,0xfffffffc),(0x38,0x02000000)):
            bad=bytearray(data)
            if offset==0x15e:bad[offset]^=1
            else:struct.pack_into('<I',bad,offset,value);struct.pack_into('<H',bad,0x15e,crc16(bad[:0x15e]))
            with self.assertRaises(ValueError):load_nds(bad)

    def test_rejects_unsupported_code_and_mutation_before_staging(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder);p=root/'homebrew.nds';p.write_bytes(ds_game());out=root/'out'
            with self.assertRaises(ValueError):recover(p,out,'0'*64,{'platform':'nds'})
            self.assertFalse(out.exists())
            data=bytearray(ds_game());struct.pack_into('<I',data,0x200,0xe7f000f0);p.write_bytes(data)
            with self.assertRaises(ValueError):recover(p,out,hashlib.sha256(data).hexdigest(),{'platform':'nds'})
            self.assertFalse(out.exists())
        for arch,data,base in [('mips',struct.pack('<III',0x1000ffff,0,0),0),('sh2',bytes.fromhex('a000e000000b0009'),0)]:
            with self.assertRaises(ValueError):Translator(data,base,arch,[base]).translate()

    @unittest.skipUnless(shutil.which('cc') or os.name=='nt','native compiler unavailable')
    def test_actual_compiled_gameplay_input_goal_and_snapshot(self):
        for platform in ('nds','ps1','genesis','sega-cd','neogeo','sega-32x','saturn','dreamcast','ps2','psp','pce'):
            with self.subTest(platform=platform),tempfile.TemporaryDirectory() as folder:
                root=Path(folder);data,profile=homebrew_fixture(platform);p=root/'input.bin';p.write_bytes(data);out=root/'port'
                r=recover(p,out,hashlib.sha256(data).hexdigest(),profile)
                self.assertFalse(r['gameplay_tested']);b=build(out,'library')
                game=ctypes.CDLL(str(out/b['artifact']));game.pt_pixels.restype=ctypes.POINTER(ctypes.c_uint32);game.pt_save.restype=ctypes.c_void_p;game.pt_error.restype=ctypes.c_char_p
                self.assertEqual(game.pt_init(),1)
                def step(keys=0,x=0,y=0,touch=0):self.assertEqual(game.pt_step(keys,x,y,touch),1,game.pt_error())
                step();w=game.pt_width();self.assertEqual(game.pt_height(),384 if platform=='nds' else 272 if platform=='psp' else 240 if platform in ('ps1','dreamcast','ps2') else 224)
                def pixel(x,y):return game.pt_pixels()[y*w+x]&0xffffff
                self.assertEqual(pixel(16,96),0x00ff00);self.assertEqual(pixel(64,96),0x0000ff)
                initial=game.pt_hash();n=game.pt_state_size();saved=ctypes.string_at(game.pt_save(),n)
                delta=8 if platform in ('neogeo','pce') else 1
                step(16);self.assertEqual(pixel(16+delta,96),0x00ff00);self.assertEqual(pixel(16,96),0)
                for _ in range(48//delta-1):step(16)
                if platform=='sega-cd':step()
                self.assertEqual(pixel(64,96),0x00ffff)
                ctypes.memmove(game.pt_save(),saved,n);self.assertEqual(game.pt_load(n),1);self.assertEqual(game.pt_hash(),initial)
                step(32);self.assertEqual(pixel(16,96),0x00ff00)
                if platform=='nds':
                    step(0,120,40,1);self.assertEqual(pixel(120,192+40),0xffffff)
                    self.assertGreater(game.pt_audio_count(),0)
                    game.pt_pcm.restype=ctypes.POINTER(ctypes.c_int16)
                    self.assertTrue(any(game.pt_pcm()[i] for i in range(game.pt_audio_count())))
                bad=bytearray(saved);bad[-1]^=1;ctypes.memmove(game.pt_save(),bytes(bad),n);self.assertEqual(game.pt_load(n),0)
                # ctypes holds the library open on Windows; release before temp cleanup.
                if os.name=='nt':
                    import _ctypes
                    _ctypes.FreeLibrary(game._handle)


if __name__=='__main__':unittest.main()

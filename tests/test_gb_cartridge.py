"""Original synthetic fixed-cartridge tests. No downloaded game inputs."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from porttool.gb_static import compile_cart, local_recipe
from porttool.homebrew import build, recover


def cartridge(program, irq='d9', kind=0, ram=0):
    data=bytearray(32768)
    data[0x100:0x103]=bytes.fromhex('c35001')
    data[0x147]=kind
    data[0x149]=ram
    data[0x14d]=(-sum(data[0x134:0x14d])-25)&255
    for addr,code in ((64,irq),(336,program)):
        payload=bytes.fromhex(code)
        data[addr:addr+len(payload)]=payload
    return bytes(data)


def source(data, root, **profile):
    p=root/'test.gb'
    p.write_bytes(data)
    out=root/'private'
    report=recover(p,out,hashlib.sha256(data).hexdigest(),dict(platform='gb',**profile))
    assert not report['gameplay_tested']
    return out


class FixedCartridge(unittest.TestCase):
    def test_unknown_input_uses_generic_roots_and_all_recipes_have_distinct_hashes(self):
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/'untitled.bin'
            path.write_bytes(cartridge('76 18fd'))
            self.assertEqual(local_recipe(path)['profile'],{'platform':'gb'})
            self.assertEqual(local_recipe(path,{'platform':'gb','interrupts':[]})['profile']['interrupts'],[])
        path=Path(__file__).parents[1]/'porttool/templates/portable/gb_profiles.json'
        profiles=json.loads(path.read_text())
        self.assertEqual(len(profiles),len({r['sha256'] for r in profiles.values()}))
        for r in profiles.values():
            self.assertEqual(r['profile']['platform'],'gb')
            self.assertRegex(r['sha256'],r'^[0-9a-f]{64}$')

    def test_rejects_invalid_profiles_and_mappings(self):
        data=cartridge('76 18fd')
        for bad in (data[:-1],cartridge('76 18fd',kind=19),cartridge('c30080'),
                    cartridge('c35101'),cartridge('d3'),cartridge('c380ff')):
            with self.assertRaises(ValueError):compile_cart(bad,{})
        for profile in ({'interrupts':[65]},{'targets':[True]},{'shared_bytes':[65535]},
                        {'hram':[[0,65534,2]]},{'hram':[[0,65408,2],[10,65409,4]]}):
            with self.assertRaises(ValueError):compile_cart(data,profile)
        code,_=compile_cart(cartridge('fe 79 18fc'),{'targets':[337],'shared_bytes':[337]})
        self.assertIn('case 337:',code)

    @unittest.skipUnless(os.name=='nt' or shutil.which('cc'),'native compiler required')
    def test_vblank_input_and_restorable_frame(self):
        # Select directions, enable VBlank and sleep. The guest handler
        # changes the first tile row on Right rather than polling on host.
        data=cartridge('3e20 e000 3e01 e0ff fb 76 18fd','f000 e601 3d ea0080 d9')
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder)
            out=source(data,root)
            result=build(out,'windows' if os.name=='nt' else 'headless')
            def run(buttons):
                proc=subprocess.run([str(out/result['artifact']),'--frames','12','--fast',
                                     '--buttons',str(buttons),'--save-at','3','--load-at','9'],
                                    check=True,capture_output=True,text=True,timeout=30)
                summary=json.loads(proc.stdout)
                self.assertEqual((summary['saves'],summary['loads']),(1,1))
                return summary['hash']
            self.assertNotEqual(run(0),run(16))

    @unittest.skipUnless(os.name=='nt' or shutil.which('cc'),'native compiler required')
    def test_register_flags_ram_dma_and_dynamic_code_guards(self):
        # A copied HRAM subroutine sets A. Exercise BCD carry, CB nibble
        # swap, RAM bank isolation and the DMA page transfer independently.
        data=bytearray(cartridge('210002 1180ff 0603 2a12 13 05 20fa cd80ff '
                                 'ea00c0 3e99 c601 27 f5 c1 79 ea01c0 '
                                 '3e0a ea0000 3e01 ea0060 ea0040 3e35 cb37 ea00a0 '
                                 'af ea0040 3ec0 e046 76 18fd',kind=3,ram=3))
        data[512:515]=bytes.fromhex('3e5a c9')
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder)
            out=source(bytes(data),root,hram=[[512,65408,3]])
            harness=out/'test.c'
            harness.write_text('''#include "game.c"
int main(void){
 if(!pt_init()||!pt_step(0,0,0,0))return 1;
 if(get(0xfe00)!=0x5a||get(0xfe01)!=0x90||get(0xa000)!=0)return 2;
 put(0x4000,1);if(get(0xa000)!=0x53)return 3;
 put(0xff80,0);machine.gb.pc=0xff80;machine.gb.halted=0;
 if(pt_step(0,0,0,0))return 4;
 pt_init();machine.gb.pc=0xc000;
 if(pt_step(0,0,0,0))return 5;
 pt_init();put(0x2000,2);if(pt_step(0,0,0,0))return 6;
 return 0;
}''')
            exe=out/('test.exe' if os.name=='nt' else 'test')
            subprocess.run(['clang' if os.name=='nt' else 'cc','-std=c11',str(harness),'-o',str(exe)],check=True)
            subprocess.run([str(exe)],check=True,timeout=10)

from pathlib import Path
import os
import shutil
import struct
import subprocess
import tempfile
import unittest

from porttool.switch_romfs import read_romfs,nro_romfs,emit_assets
from porttool.switch_arm64 import recover
from test_arm64 import original_arm64_fixture
from switch_romfs_fixture import pack_romfs


class RomFSTests(unittest.TestCase):
    def test_tree_paths_empty_files_and_asset_bounds(self):
        raw=pack_romfs({'levels/one.bin':b'\x01\x02\x03\x04\x05\x06\x07','empty':b'','unicode/caf\u00e9.txt':b'ok'})
        self.assertEqual({v['path']:v['data'] for v in read_romfs(raw)},
                         {'levels/one.bin':bytes(range(1,8)),'empty':b'','unicode/caf\u00e9.txt':b'ok'})
        source,report=emit_assets(raw);self.assertTrue(report['present']);self.assertEqual(report['files'],3)
        self.assertIn('PORTTOOL_PRIVATE_GAME_DATA',source)
        from porttool.exchange import check_text
        with self.assertRaisesRegex(ValueError,'stay local'):check_text(source)
        tail=struct.pack('<4sI6Q',b'ASET',0,0,0,0,0,56,len(raw))+raw
        self.assertEqual(nro_romfs(tail),raw)
        for offset,value in ((40,55),(48,len(raw)+1)):
            bad=bytearray(tail);struct.pack_into('<Q',bad,offset,value)
            with self.assertRaises(ValueError):nro_romfs(bad)
        self.assertEqual(read_romfs(pack_romfs({})),[])

    def test_rejects_traversal_cycles_overlapping_tables_and_file_extents(self):
        raw=pack_romfs({'levels/one.bin':b'1234567','empty':b''})
        h=struct.unpack_from('<10Q',raw)
        mutations=[]
        bad=bytearray(raw);struct.pack_into('<Q',bad,24,h[1]);mutations.append(bad)
        bad=bytearray(raw);struct.pack_into('<I',bad,h[3]+8,0);mutations.append(bad)
        bad=bytearray(raw);struct.pack_into('<I',bad,h[7]+24,0x1234);mutations.append(bad)
        bad=bytearray(raw);struct.pack_into('<Q',bad,h[7]+16,2**64-1);mutations.append(bad)
        bad=bytearray(raw);pos=bad.index(b'one.bin');bad[pos:pos+7]=b'../oops';mutations.append(bad)
        for data in mutations:
            with self.assertRaises(ValueError):read_romfs(bytes(data))

    @unittest.skipUnless(shutil.which('cc') or shutil.which('clang'),'native compiler required')
    def test_readonly_libnx_file_abi_and_saved_mount_state(self):
        cc=shutil.which('clang') or shutil.which('cc')
        with tempfile.TemporaryDirectory() as temporary:
            root=Path(temporary);nro,elf=original_arm64_fixture(root);out=root/'port'
            report=recover(nro,elf,out,romfs=pack_romfs({'levels/one.bin':bytes(range(1,8))}))
            self.assertEqual(report['romfs']['files'],1)
            source=r'''
#define A64_HEADLESS 1
#define A64_BUILD_ID "0000000000000000000000000000000000000000000000000000000000000000"
#define main runtime_main
#include "runtime.c"
#undef main
#include <assert.h>
static uint64_t call(const char*name,uint64_t a,uint64_t b,uint64_t d,uint64_t e){
 machine.x[0]=a;machine.x[1]=b;machine.x[2]=d;machine.x[3]=e;a64_import(&machine,name);assert(!machine.failed);return machine.x[0];
}
int main(void){
 assert(game_start());uint64_t name=A64_BASE+0x5000,mode=name+256,dest=name+512;
 strcpy((char*)a64_pointer(&machine,name,128),"romfs:/levels/one.bin");strcpy((char*)a64_pointer(&machine,mode,8),"rb");
 assert(!call("fopen",name,mode,0,0));assert(call("romfsInit",0,0,0,0)==0);
 uint64_t f=call("fopen",name,mode,0,0);assert(f);assert(!snapshot(0));
 assert(call("fread",dest,2,4,f)==3);assert(!memcmp(a64_pointer(&machine,dest,7),"\1\2\3\4\5\6\7",7));
 assert(call("ftell",f,0,0,0)==7);assert(call("fwrite",dest,1,2,f)==0);
 assert(call("fseek",f,(uint64_t)-2,2,0)==0);assert(call("fread",dest,1,3,f)==2);
 assert(a64_load(&machine,dest,2)==0x0706);assert(call("fclose",f,0,0,0)==0);
 assert(call("stat",name,dest,0,0)==0);assert(a64_load(&machine,dest+16,8)==7);assert((a64_load(&machine,dest+4,4)&0222)==0);
 strcpy((char*)a64_pointer(&machine,mode,8),"wb");assert(!call("fopen",name,mode,0,0));
 assert(call("remove",name,0,0,0)==UINT64_MAX);
 assert(snapshot(0));call("romfsExit",0,0,0,0);assert(!machine.romfs_mounted);assert(snapshot(1));assert(machine.romfs_mounted);
 strcpy((char*)a64_pointer(&machine,name,128),"romfs:/levels/../one.bin");assert(!call("fopen",name,mode,0,0));
 free(machine.mem);puts("romfs-ok");return 0;
}
'''
            (out/'probe.c').write_text(source)
            exe=out/('probe.exe' if os.name=='nt' else 'probe')
            command=[cc,'-std=c11','-O2',str(out/'probe.c'),'-I',str(out),'-o',str(exe)]
            if os.name!='nt':command+=['-lm']
            subprocess.run(command,check=True,capture_output=True,text=True)
            result=subprocess.run([str(exe)],cwd=out,check=True,capture_output=True,text=True,timeout=30)
            self.assertIn('romfs-ok',result.stdout)


if __name__=='__main__':unittest.main()

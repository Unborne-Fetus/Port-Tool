import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from zipfile import ZipFile

from porttool.arcade import assemble_z80
from porttool.z80c import emit_z80


@unittest.skipUnless(shutil.which("cc") or shutil.which("clang"), "A native C compiler is required")
class Z80StartupCTests(unittest.TestCase):
    def test_compiled_startup_preserves_state_cycles_and_explicit_stop(self):
        # LD SP; LD A; LD [nn], A; IM1; XOR A; LD B,2; LD HL; LD [HL], A;
        # INC HL; DJNZ back two instructions; JP; unreachable NOPs; HALT.
        data = bytes.fromhex("310099 3ea5 320080 ed56 af 0602 210080 77 23 10fc c31900 00 00 76")
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            zf = root / "fixture.zip"
            with ZipFile(zf, "w") as z:
                z.writestr("fixture", data)
            manifest = root / "manifest.json"
            manifest.write_text(json.dumps({"schema":"porttool.arcade-z80-layout/1","chips":[
                {"cpu":"main","member":"fixture","address":0,"size":len(data),"sha256":hashlib.sha256(data).hexdigest()}
            ]}))
            maps = root / "maps"
            assemble_z80(zf, manifest, maps)
            c = root / "startup.c"
            run = subprocess.run([sys.executable, "-m", "porttool", "emit-z80-startup",
                                  str(maps),"main",str(c),"--entry","0"],
                                 capture_output=True,text=True,check=True)
            report = json.loads(run.stdout)
            self.assertFalse(report["complete"])
            self.assertTrue(report["translated_sites"])
            with self.assertRaises(FileExistsError):
                emit_z80(maps,"main",[0],c)
            harness = root / "harness.c"
            harness.write_text('''
#include "startup.c"
#include <assert.h>
static uint8_t ram[65536];
static unsigned writes;
static uint8_t r(void *ctx, uint16_t address) {(void)ctx;return ram[address];}
static void w(void *ctx, uint16_t address,uint8_t value) {
    (void)ctx;if (++writes == 1) assert(address==0x8000 && value==0xa5);
    ram[address]=value;
}
int main(void) {
    PortToolZ80 s = {0};
    assert(porttool_z80_run(&s,1,0,r,w)==PORTTOOL_Z80_BUDGET && s.pc==3 && s.cycles==10);
    assert(porttool_z80_run(&s,100,0,r,w)==PORTTOOL_Z80_HALT_NEEDS_INTERRUPT);
    assert(s.sp==0x9900 && s.a==0 && s.f==0x44 && s.interrupt_mode==1 && s.b==0);
    assert(s.pc==26 && s.h==0x80 && s.l==2 && writes==3 && s.cycles==120);
    assert(ram[0x8000]==0 && ram[0x8001]==0);
    assert(porttool_z80_run(&s,1,0,r,w)==PORTTOOL_Z80_HALT_NEEDS_INTERRUPT);
    s.a=0x7f; s.f=0; porttool_z80_add(&s,1,0);
    assert(s.a==0x80 && s.f==0x94);
    s.a=0xff; s.f=0; porttool_z80_add(&s,1,0);
    assert(s.a==0 && s.f==0x51);
    porttool_z80_add(&s,1,1);
    assert(s.a==2 && s.f==0);
    s.a=0x80; porttool_z80_subtract(&s,1,0,0);
    assert(s.a==0x7f && s.f==0x3e);
    s.a=0x20; porttool_z80_subtract(&s,0x28,0,1);
    assert(s.a==0x20 && s.f==0xbb);
    s.f=1; assert(porttool_z80_incdec(&s,0x7f,0)==0x80 && s.f==0x95);
    s.f=1; assert(porttool_z80_incdec(&s,0x80,1)==0x7f && s.f==0x3f);
    s.h=0x7f; s.l=0xff; s.f=0x40; porttool_z80_hl_alu(&s,1,0);
    assert(s.h==0x80 && s.l==0 && s.f==0x50);
    s.h=0x7f; s.l=0xff; s.f=0; porttool_z80_hl_alu(&s,1,1);
    assert(s.h==0x80 && s.l==0 && s.f==0x94);
    s.h=0; s.l=0; s.f=1; porttool_z80_hl_alu(&s,0,2);
    assert(s.h==0xff && s.l==0xff && s.f==0xbb);
    s.a=0x80; s.f=0x40; porttool_z80_rotate_a(&s,0);
    assert(s.a==1 && s.f==0x41);
    porttool_z80_logic(&s,1,1);
    assert(s.a==0 && s.f==0x44);
    s.f=0; assert(porttool_z80_cb_rotate(&s,1,3)==0 && s.f==0x45);
    s.f=1; assert(porttool_z80_cb_rotate(&s,0x80,2)==1 && s.f==1);
    s.f=0; assert(porttool_z80_cb_rotate(&s,0x81,5)==0xc0 && s.f==0x85);
    s.f=1; porttool_z80_cb_test(&s,0x88,7); assert(s.f==0x99);
    s.a=0x09; s.f=0; porttool_z80_add(&s,1,0); porttool_z80_daa(&s); assert(s.a==0x10 && s.f==0x10);
    s.a=0x95; s.f=0; porttool_z80_add(&s,0x15,0); porttool_z80_daa(&s); assert(s.a==0x10 && s.f==0x11);
    s.a=0; s.f=0; porttool_z80_subtract(&s,1,0,0); porttool_z80_daa(&s); assert(s.a==0x99 && s.f==0x8f);
    s.h=0x90;s.l=0;s.a=0x12;s.f=1;ram[0x9000]=0x34;
    porttool_z80_nibbles(&s,0,r,w,0); assert(s.a==0x14 && ram[0x9000]==0x23 && s.wz==0x9001 && s.f==5);
    porttool_z80_nibbles(&s,0,r,w,1); assert(s.a==0x12 && ram[0x9000]==0x34 && s.f==5);
}
''')
            out = root / ("run.exe" if sys.platform == "win32" else "run")
            cc = shutil.which("cc") or shutil.which("clang")
            subprocess.run([cc,"-std=c11","-Wall","-Wextra","-Werror",str(harness),"-o",str(out)],check=True)
            subprocess.run([str(out)],check=True,cwd=root)

    def test_compiled_calls_return_to_precompiled_pc_and_preserve_alt_registers(self):
        # Primary B=12, shadow B=34; nested function temporarily pushes and
        # rewrites BC, then the caller switches back and halts.
        data = bytes.fromhex("310090 0612 d9 0634 cd1000 d9 76 00 00 00 c5 0656 c1 c9 edb0 edb8 ed73ffff ed7bffff 22ffff 2affff dd210190 dd36ffa5 dd7eff dde5 dd210000 dde1 ddcbff46 110100 dd19 ddcbfe86 76 00373f76")
        halves_entry=len(data)
        data+=bytes.fromhex("dd2612 dd2efe dd2c dd6f dd7c dd85 76")
        bit_entry=len(data)
        data+=bytes.fromhex("cb7e 76 dd35ff ddbeff fd347f fd867f e3 dde3 76")
        with TemporaryDirectory() as tmp:
            root=Path(tmp); archive=root/"test.zip"; layout=root/"map.json"
            with ZipFile(archive, "w") as z:
                z.writestr("prog",data)
            layout.write_text(json.dumps({"schema":"porttool.arcade-z80-layout/1","chips":[
                {"cpu":"main","member":"prog","size":len(data),"address":0,"sha256":hashlib.sha256(data).hexdigest()}
            ]}))
            maps=root/"maps"
            assemble_z80(archive,layout,maps)
            emit_z80(maps,"main",[0,21,39,halves_entry-4,halves_entry,bit_entry,bit_entry+3],root/"startup.c",index_halves=True)
            harness=root/"harness.c"
            harness.write_text('''
#include "startup.c"
#include <assert.h>
static uint8_t ram[65536];
static uint8_t r(void *ctx, uint16_t addr) {(void)ctx; return ram[addr];}
static void w(void *ctx,uint16_t addr,uint8_t value) {(void)ctx; ram[addr]=value;}
int main(void){
    PortToolZ80 s={0};
    assert(porttool_z80_run(&s,32,0,r,w)==PORTTOOL_Z80_HALT_NEEDS_INTERRUPT);
    assert(s.pc==13 && s.sp==0x9000 && s.b==0x12 && s.b_alt==0x34 && s.cycles==91);
    assert(ram[0x8ffe]==11 && ram[0x8ffd]==0x34);
    s=(PortToolZ80){.pc=21,.a=1,.f=0x41,.c=2,.h=0x80,.d=0x90};
    ram[0x8000]=7; ram[0x8001]=1;
    assert(porttool_z80_run(&s,1,0,r,w)==PORTTOOL_Z80_BUDGET);
    assert(s.pc==21 && s.cycles==21 && s.c==1 && s.f==0x45 && ram[0x9000]==7);
    assert(porttool_z80_run(&s,1,0,r,w)==PORTTOOL_Z80_BUDGET);
    assert(s.pc==23 && s.cycles==37 && s.c==0 && s.f==0x61 && ram[0x9001]==1);
    s=(PortToolZ80){.pc=23,.c=2,.h=0x80,.l=1,.d=0x91,.e=1};
    assert(porttool_z80_run(&s,2,0,r,w)==PORTTOOL_Z80_BUDGET);
    assert(s.pc==25 && s.cycles==37 && s.c==0 && s.h==0x7f && s.l==0xff);
    assert(s.d==0x90 && s.e==0xff && ram[0x9100]==7 && ram[0x9101]==1);
    s=(PortToolZ80){.pc=25,.sp=0xface};
    assert(porttool_z80_run(&s,1,0,r,w)==PORTTOOL_Z80_BUDGET);
    assert(s.pc==29 && s.cycles==20 && ram[0xffff]==0xce && ram[0]==0xfa);
    s.sp=0;
    assert(porttool_z80_run(&s,1,0,r,w)==PORTTOOL_Z80_BUDGET);
    assert(s.pc==33 && s.cycles==40 && s.sp==0xface);
    s.h=0x23;s.l=0x45;
    assert(porttool_z80_run(&s,1,0,r,w)==PORTTOOL_Z80_BUDGET);
    assert(s.pc==36 && s.cycles==56 && ram[0xffff]==0x45 && ram[0]==0x23);
    s.h=0;s.l=0;
    assert(porttool_z80_run(&s,1,0,r,w)==PORTTOOL_Z80_BUDGET);
    assert(s.pc==39 && s.cycles==72 && s.h==0x23 && s.l==0x45);
    s.sp=0x9900;
    assert(porttool_z80_run(&s,16,0,r,w)==PORTTOOL_Z80_HALT_NEEDS_INTERRUPT);
    assert(s.ix==0x9002 && s.sp==0x9900 && s.a==0xa5 && ram[0x9000]==0xa4);
    assert(s.cycles==239 && s.f==0);
    s=(PortToolZ80){.pc=(uint16_t)(s.pc),.f=0x68};
    assert(porttool_z80_run(&s,2,0,r,w)==PORTTOOL_Z80_BUDGET);
    assert(s.f==0x69 && s.q_mask==0 && s.cycles==8);
    assert(porttool_z80_run(&s,2,0,r,w)==PORTTOOL_Z80_HALT_NEEDS_INTERRUPT);
    assert(s.f==0x50 && s.cycles==16);
    s=(PortToolZ80){.pc=s.pc,.a=0x35};
    assert(porttool_z80_run(&s,16,0,r,w)==PORTTOOL_Z80_HALT_NEEDS_INTERRUPT);
    assert(s.ix==0x1235 && s.a==0x47 && s.cycles==58);
    s=(PortToolZ80){.pc=s.pc,.h=0x80,.wz=0x2800,.f=1};ram[0x8000]=0x80;
    assert(porttool_z80_run(&s,3,0,r,w)==PORTTOOL_Z80_HALT_NEEDS_INTERRUPT);
    assert(s.f==0xb9 && s.cycles==16);
    s=(PortToolZ80){.pc=s.pc,.ix=0x8001,.iy=0xff82,.a=0x10,.f=1};
    ram[0x8000]=0x10; ram[1]=0x7f;
    assert(porttool_z80_run(&s,1,0,r,w)==PORTTOOL_Z80_BUDGET);
    assert(s.wz==0x8000 && ram[0x8000]==0x0f && s.cycles==23 && s.f==0x1b);
    assert(porttool_z80_run(&s,1,0,r,w)==PORTTOOL_Z80_BUDGET);
    assert(s.a==0x10 && s.f==0x1a && s.cycles==42);
    assert(porttool_z80_run(&s,2,0,r,w)==PORTTOOL_Z80_BUDGET);
    assert(s.wz==1 && ram[1]==0x80 && s.a==0x90 && s.cycles==84);
    s.sp=0xffff; s.h=0xa1; s.l=0xb2; ram[0xffff]=0xc3; ram[0]=0xd4;
    assert(porttool_z80_run(&s,1,0,r,w)==PORTTOOL_Z80_BUDGET);
    assert(s.sp==0xffff && s.h==0xd4 && s.l==0xc3 && s.wz==0xd4c3);
    assert(ram[0xffff]==0xb2 && ram[0]==0xa1 && s.cycles==103);
    assert(porttool_z80_run(&s,2,0,r,w)==PORTTOOL_Z80_HALT_NEEDS_INTERRUPT);
    assert(s.ix==0xa1b2 && s.wz==0xa1b2 && ram[0xffff]==1 && ram[0]==0x80 && s.cycles==130);

}
''')
            out=root/("probe.exe" if sys.platform=="win32" else "probe")
            subprocess.run([shutil.which("cc") or shutil.which("clang"),"-std=c11","-Wall","-Wextra","-Werror",
                            str(harness),"-o",str(out)],check=True)
            subprocess.run([str(out)],check=True,cwd=root)

    def test_ei_delay_im1_nmi_and_halt_resume(self):
        chips={0:bytes.fromhex("310090 ed56 fb 00 76"),0x38:bytes.fromhex("ed4d"),0x66:bytes.fromhex("ed45")}
        with TemporaryDirectory() as tmp:
            root=Path(tmp); archive=root/"int.zip"; layout=root/"map.json"
            table=[]
            with ZipFile(archive,"w") as z:
                for address,data in chips.items():
                    name=f"code-{address}"
                    z.writestr(name,data)
                    table.append({"cpu":"main","member":name,"size":len(data),
                                  "address":address,"sha256":hashlib.sha256(data).hexdigest()})
            layout.write_text(json.dumps({"schema":"porttool.arcade-z80-layout/1","chips":table}))
            maps=root/"maps"; assemble_z80(archive,layout,maps)
            emit_z80(maps,"main",[0,0x38,0x66],root/"startup.c")
            harness=root/"harness.c"
            harness.write_text('''
#include "startup.c"
#include <assert.h>
static uint8_t ram[65536];
static uint8_t r(void *bus,uint16_t addr){(void)bus;return ram[addr];}
static void w(void *bus,uint16_t addr,uint8_t value){(void)bus;ram[addr]=value;}
int main(void){
    PortToolZ80 s={0};
    assert(porttool_z80_run(&s,3,0,r,w)==PORTTOOL_Z80_BUDGET);
    assert(s.pc==6 && s.iff==3 && s.ei_delay==1 && s.cycles==22);
    assert(porttool_z80_interrupt(&s,0,0,w)==0 && s.sp==0x9000);
    assert(porttool_z80_run(&s,1,0,r,w)==PORTTOOL_Z80_BUDGET);
    assert(porttool_z80_interrupt(&s,0,0,w)==1 && s.pc==0x38 && s.cycles==39);
    assert(s.sp==0x8ffe && ram[0x8ffe]==7 && s.iff==0);
    assert(porttool_z80_run(&s,2,0,r,w)==PORTTOOL_Z80_HALT_NEEDS_INTERRUPT);
    assert(s.pc==8 && s.halted && s.cycles==57);
    assert(porttool_z80_interrupt(&s,1,0,w)==1 && s.pc==0x66 && !s.halted);
    assert(porttool_z80_run(&s,1,0,r,w)==PORTTOOL_Z80_BUDGET && s.pc==8 && s.cycles==82);
    s.iff=3; s.interrupt_mode=0;
    assert(porttool_z80_interrupt(&s,0,0,w)==-1 && s.cycles==82);
    assert(porttool_z80_interrupt(&s,1,0,w)==1 && s.iff==2);
    assert(porttool_z80_interrupt(&s,1,0,w)==1 && s.iff==2);
    assert(porttool_z80_run(&s,2,0,r,w)==PORTTOOL_Z80_BUDGET && s.iff==3 && s.pc==8);
}
''')
            out=root/("probe.exe" if sys.platform=="win32" else "probe")
            subprocess.run([shutil.which("cc") or shutil.which("clang"),"-std=c11","-Wall","-Wextra","-Werror",
                            str(harness),"-o",str(out)],check=True)
            subprocess.run([str(out)],check=True,cwd=root)

    def test_refresh_fetch_counts_and_cpi_flags_in_compiled_code(self):
        program=bytes.fromhex("3e fe ed 4f 00 cb 00 ed 5f 76") + bytes(6) + bytes.fromhex("ed a1 76")
        with TemporaryDirectory() as tmp:
            root=Path(tmp)
            zf=root/"fixture.zip"
            with ZipFile(zf,"w") as z:z.writestr("fixture",program)
            config=root/"layout.json"
            config.write_text(json.dumps({"schema":"porttool.arcade-z80-layout/1","chips":[
                {"cpu":"main","member":"fixture","address":0,"size":len(program),
                 "sha256":hashlib.sha256(program).hexdigest()}]}))
            maps=root/"maps"
            assemble_z80(zf,config,maps)
            report=emit_z80(maps,"main",[0,16],root/"startup.c")
            self.assertEqual(report["unsupported_sites"],[])
            harness=root/"harness.c"
            harness.write_text('''
#include "startup.c"
#include <assert.h>
static uint8_t mem[65536];
static uint8_t read_byte(void *b,uint16_t a){(void)b;return mem[a];}
static void write_byte(void *b,uint16_t a,uint8_t v){(void)b;mem[a]=v;}
int main(void){
  PortToolZ80 s={0};s.b=0x80;s.iff=2;s.sp=0x9000;
  assert(porttool_z80_run(&s,20,0,read_byte,write_byte)==PORTTOOL_Z80_HALT_NEEDS_INTERRUPT);
  assert(s.r==0x84 && s.a==0x83 && s.f==0x85 && s.cycles==41 && s.pc==10);
  porttool_z80_m1(&s,125);
  assert(s.r==0x81);
  assert(porttool_z80_interrupt(&s,0,0,write_byte)==0 && s.r==0x81);
  assert(porttool_z80_interrupt(&s,1,0,write_byte)==1 && s.r==0x82 && s.cycles==52);
  s=(PortToolZ80){.pc=16,.a=0x10,.f=1,.h=0x80,.c=2,.wz=0xffff};
  mem[0x8000]=1;
  assert(porttool_z80_run(&s,1,0,read_byte,write_byte)==PORTTOOL_Z80_BUDGET);
  assert(s.pc==18 && s.cycles==16 && s.r==2 && s.wz==0 && s.a==0x10);
  assert(s.h==0x80 && s.l==1 && s.b==0 && s.c==1 && s.f==0x3f);
  s=(PortToolZ80){.pc=16,.a=1,.h=0x80,.c=1};
  assert(porttool_z80_run(&s,1,0,read_byte,write_byte)==PORTTOOL_Z80_BUDGET);
  assert(s.f==0x42 && s.c==0 && s.l==1);
  return 0;
}
''')
            exe=root/"test"
            subprocess.run([shutil.which("cc") or shutil.which("clang"),"-std=c11","-Wall","-Wextra","-Werror",
                            str(harness),"-o",str(exe)],check=True,capture_output=True)
            subprocess.run([str(exe)],check=True,capture_output=True)

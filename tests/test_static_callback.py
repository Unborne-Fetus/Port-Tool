"""CPU specification edge cases independent of the gameplay fixture logic."""
from pathlib import Path
import os
import shutil
import struct
import subprocess
import tempfile
import unittest
from porttool.static_callback import Translator


class CallbackSemanticsTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which('cc') or os.name=='nt','native compiler unavailable')
    def test_arithmetic_flags_shifts_and_address_register_width(self):
        core=(Path(__file__).parents[1]/'porttool/templates/portable/core.h').read_text()
        cases=[
            # BEQ samples r1 before ADDIU. JR captures RA before the slot clears it.
            ('mips',struct.pack('<5I',0x10200002,0x24210001,0x24020007,0x03e00008,0x241f0000),
             's.r[31]=0xffffffffu;', 's.r[1]==1&&s.r[2]==0&&s.r[31]==0'),
            ('mips',struct.pack('<5I',0x10200002,0x24210001,0x24020007,0x03e00008,0x241f0000),
             's.r[31]=0xffffffffu;s.r[1]=1;', 's.r[1]==2&&s.r[2]==7&&s.r[31]==0'),
            # BT/S takes the old T flag, while CMP/EQ in its slot updates T.
            ('sh2',bytes.fromhex('8d013010e207000b7101'),
             's.pr=0xffffffffu;s.t=1;s.r[1]=1;', 's.t==0&&s.r[2]==0&&s.r[1]==2'),
            ('sh4',bytes.fromhex('018d103007e20b000171'),
             's.pr=0xffffffffu;', 's.t==1&&s.r[2]==7&&s.r[1]==1'),
            # MOVS R0,R1,RRX preserves bit 0 as carry and shifts old carry in.
            ('arm',struct.pack('<II',0xe1b00061,0xe12fff1e),
             's.r[1]=1;s.c=1;s.r[14]=0xffffffffu;',
             's.r[0]==0x80000000u&&s.c==1&&s.n==1&&s.z==0'),
            # ADDQ.W to an address register operates on all 32 bits, no flags.
            ('m68k',bytes.fromhex('52484e75'),
             's.r[8]=65535;s.z=s.c=s.v=1;s.r[15]=0x3000;mem[0x3000]=mem[0x3001]=mem[0x3002]=mem[0x3003]=255;',
             's.r[8]==65536&&s.z==1&&s.c==1&&s.v==1'),
            # 8-bit ADC and SBC have different signed overflow/carry rules.
            ('huc6280',bytes.fromhex('a97f18690160'),
             's.r[3]=253;hpush(&s,255);hpush(&s,254);',
             's.r[0]==128&&s.v==1&&s.c==0&&s.n==1&&s.z==0'),
            ('huc6280',bytes.fromhex('a98038e90160'),
             's.r[3]=253;hpush(&s,255);hpush(&s,254);',
             's.r[0]==127&&s.v==1&&s.c==1&&s.n==0&&s.z==0'),
            ('sh2',bytes.fromhex('301c3020000b0009'),
             's.r[0]=0xffffffffu;s.r[1]=1;s.r[2]=0;s.pr=0xffffffffu;',
             's.r[0]==0&&s.t==1'),
            ('mips',struct.pack('<III',0x00020fc3,0x03e00008,0),
             's.r[2]=0x80000000u;s.r[31]=0xffffffffu;',
             's.r[1]==0xffffffffu'),
        ]
        for arch,data,initial,expected in cases:
            with self.subTest(architecture=arch),tempfile.TemporaryDirectory() as folder:
                code,_=Translator(data,0,arch,[0]).translate()
                big=arch in ('m68k','sh2')
                host=f'''
static unsigned char mem[65536];
static uint32_t rd(Cpu*s,uint32_t a,unsigned w){{uint32_t v=0;if(a>65536-w){{fail(s,"bounds");return 0;}}for(unsigned i=0;i<w;i++)v|=(uint32_t)mem[a+i]<<(8*({ 'w-1-i' if big else 'i' }));return v;}}
static void wr(Cpu*s,uint32_t a,unsigned w,uint32_t v){{if(a>65536-w){{fail(s,"bounds");return;}}for(unsigned i=0;i<w;i++)mem[a+i]=(unsigned char)(v>>(8*({ 'w-1-i' if big else 'i' })));}}
static void service(Cpu*s,unsigned id){{(void)id;fail(s,"unexpected service");}}
static void h_mpr(Cpu*s,unsigned m,unsigned v){{(void)s;(void)m;(void)v;}}
'''
                main=f'int main(void){{Cpu s={{0}};{initial}if(!guest_run(&s,100))return 1;return !({expected});}}'
                root=Path(folder);src=root/'proof.c';exe=root/('proof.exe' if os.name=='nt' else 'proof');src.write_text(core+host+code+main)
                subprocess.run(['clang' if os.name=='nt' else 'cc','-std=c11',str(src),'-o',str(exe)],check=True,capture_output=True,text=True)
                subprocess.run([str(exe)],check=True)

    def test_unknown_instructions_decimal_mode_and_operand_targets_reject(self):
        cases=[('sh2',bytes.fromhex('000ba0000009')),
               ('sh4',bytes.fromhex('0b0000d1')),
               ('mips',struct.pack('<II',0x03e00008,0x03e00008)),
               ('mips',struct.pack('<II',0x03e00008,0x8c020000)),
               ('mips',struct.pack('<4I',0x10000000,0,0x03e00008,0)),
               ('arm',struct.pack('<I',0xe7f000f0)),('mips',struct.pack('<I',0x0000000c)),
               ('sh2',bytes.fromhex('ffff')),('m68k',bytes.fromhex('4e70')),('huc6280',bytes.fromhex('f860')),
               # BRA targets its own 16-bit displacement, not an instruction.
               ('m68k',bytes.fromhex('600000004e75'))]
        for arch,data in cases:
            with self.subTest(architecture=arch),self.assertRaises(ValueError):Translator(data,0,arch,[0]).translate()

from pathlib import Path
import struct
import tempfile
import unittest

from porttool.pre2007 import coverage,inspect_console


def elf(platform,descriptor=False):
    data=bytearray(512)
    wide=platform=='ps3';endian='>' if wide else '<';machine=21 if wide else 40
    data[:16]=b'\x7fELF'+bytes([2 if wide else 1,2 if wide else 1,1])+bytes(9)
    count=2 if descriptor else 1
    if wide:
        struct.pack_into('>HHIQQQIHHHHHH',data,16,2,machine,1,0x20000 if descriptor else 0x10000,64,0,0,64,56,count,0,0,0)
        struct.pack_into('>IIQQQQQQ',data,64,1,5,256,0x10000,0x10000,4,4,4)
        data[256:260]=bytes.fromhex('4e800020')
        if descriptor:
            struct.pack_into('>IIQQQQQQ',data,120,1,6,264,0x20000,0x20000,16,16,8)
            struct.pack_into('>QQ',data,264,0x10000,0x30000)
    else:
        struct.pack_into('<HHIIIIIHHHHHH',data,16,2,machine,1,0x10000,52,0,0,52,32,1,0,0,0)
        struct.pack_into('<IIIIIIII',data,52,1,256,0x10000,0x10000,4,4,5,4)
        data[256:260]=bytes.fromhex('1eff2fe1')
    return data


class ConsoleInspectionTests(unittest.TestCase):
    def inspect(self,data,platform):
        with tempfile.TemporaryDirectory() as folder:
            source=Path(folder)/'renamed.bin';source.write_bytes(data)
            return inspect_console(source,platform)

    def test_ps3_ppu_and_opd_entry_are_not_a_playable_port(self):
        result=self.inspect(elf('ps3',True),'ps3')
        self.assertEqual(result['image']['entry'],0x10000)
        self.assertEqual(result['image']['metadata']['entry_descriptor'],0x20000)
        self.assertEqual(result['image']['metadata']['toc'],0x30000)
        self.assertFalse(any(result[k] for k in ('recovered','compiled','launched','gameplay_tested')))
        for off,value in ((16,3),(18,40),(256,0)):
            data=elf('ps3',True)
            if off==256:struct.pack_into('>Q',data,264,0x40000)
            else:struct.pack_into('>H',data,off,value)
            with self.assertRaises(ValueError):self.inspect(data,'ps3')
        data=elf('ps3',True);struct.pack_into('>Q',data,120+16,0x10000)
        with self.assertRaisesRegex(ValueError,'Overlapping'):self.inspect(data,'ps3')
        with self.assertRaises(ValueError):self.inspect(b'SCE\0'+bytes(508),'ps3')

    def test_arm_and_wii_dol_load_maps_and_wrong_architecture(self):
        self.assertEqual(self.inspect(elf('3do'),'3do')['image']['architecture'],'arm')
        with self.assertRaises(ValueError):self.inspect(elf('3do'),'ps3')
        data=bytearray(260);struct.pack_into('>I',data,0,256)
        struct.pack_into('>I',data,18*4,0x80004000);struct.pack_into('>I',data,36*4,4)
        struct.pack_into('>I',data,56*4,0x80004000);data[256:260]=bytes.fromhex('4e800020')
        result=self.inspect(data,'wii');self.assertEqual(result['image']['entry'],0x80004000)
        with self.assertRaises(ValueError):self.inspect(data[:-1],'wii')
        struct.pack_into('>I',data,56*4,0x80005000)
        with self.assertRaises(ValueError):self.inspect(data,'wii')

    def test_lynx_geometry_and_wonderswan_footer_checksum(self):
        data=bytearray(64+(128<<10));data[:4]=b'LYNX';struct.pack_into('<HHH',data,4,512,0,1)
        self.assertEqual(self.inspect(data,'lynx')['image']['metadata']['bank0_page_bytes'],512)
        with self.assertRaises(ValueError):self.inspect(data[:-1],'lynx')
        data=bytearray(128<<10);data[-16]=0xea;data[-13:-11]=b'\x00\xf0'
        data[-2:]=(sum(data[:-2])&65535).to_bytes(2,'little')
        result=self.inspect(data,'wonderswan');self.assertTrue(result['image']['metadata']['checksum_valid'])
        self.assertEqual(result['image']['entry'],0xf0000)
        data[8]^=1
        with self.assertRaisesRegex(ValueError,'checksum'):self.inspect(data,'wonderswan')
        data[-9]=1;data[-2:]=(sum(data[:-2])&65535).to_bytes(2,'little')
        self.assertTrue(self.inspect(data,'wonderswan-color')['image']['metadata']['requires_colour'])
        with self.assertRaisesRegex(ValueError,'Colour-only'):self.inspect(data,'wonderswan')

    def test_unimplemented_systems_fail_explicitly_without_staging_a_build(self):
        rows=coverage();self.assertEqual(len(rows),19)
        for row in rows:
            self.assertFalse(row['gameplay_verified'])
            if not row['inspect_available']:
                with self.subTest(platform=row['id']),self.assertRaises(ValueError):inspect_console(Path('does-not-exist'),row['id'])
        self.assertFalse(next(r for r in rows if r['id']=='ps3')['player_available'])


if __name__=='__main__':unittest.main()

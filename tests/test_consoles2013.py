from pathlib import Path
import struct
import tempfile
import unittest
import zlib

from porttool.consoles2013 import coverage,inspect_console,read_3dsx,read_rpx


def sony_elf(vita=False,kind=2,thumb=False):
    data=bytearray(260);data[:16]=b'\x7fELF'+bytes([1 if vita else 2,1,1])+bytes(9)
    address=0x10000 if vita else 0x400000
    if vita:
        struct.pack_into('<HHIIIIIHHHHHH',data,16,kind,40,1,address+thumb,52,0,0,52,32,1,0,0,0)
        struct.pack_into('<8I',data,52,1,256,address,address,4,4,5,4)
        data[256:]=bytes.fromhex('704700bf') if thumb else bytes.fromhex('1eff2fe1')
    else:
        struct.pack_into('<HHIQQQIHHHHHH',data,16,kind,62,1,address,64,0,0,64,56,1,0,0,0)
        struct.pack_into('<II6Q',data,64,1,5,256,address,address,4,4,4)
        data[256:]=bytes.fromhex('31c0c390')
    return data


def rpx(payload=bytes.fromhex('4e800020'),declared=4):
    body=struct.pack('>I',declared)+zlib.compress(payload)
    data=bytearray(256)+body;data[:16]=b'\x7fELF\x01\x02\x01'+bytes(9)
    struct.pack_into('>HHIIIIIHHHHHH',data,16,0xfe01,20,1,0x2000000,0,52,0,52,0,0,40,2,0)
    struct.pack_into('>10I',data,92,0,1,0x08000006,0x2000000,256,len(body),0,0,4,0)
    return data


class Console2013Tests(unittest.TestCase):
    def inspect(self,data,platform):
        with tempfile.TemporaryDirectory() as temporary:
            source=Path(temporary)/'unknown.bin';source.write_bytes(data)
            return inspect_console(source,platform)

    def test_scope_keeps_earlier_backends_and_no_false_players(self):
        old=coverage(2006);new=coverage(2013)
        self.assertEqual(new[:len(old)],old)
        extra={row['id']:row for row in new if row['year']>2006}
        self.assertEqual(set(extra),{'3ds','vita','wiiu','ps4'})
        self.assertTrue(all(row['inspect_available'] and not row['player_available'] and not row['gameplay_verified'] for row in extra.values()))
        self.assertFalse(any('xbox' in row['id'] for row in new))

    def test_3dsx_relocation_extents_are_checked_without_execution(self):
        data=struct.pack('<4sHH6I6I',b'3DSX',32,8,0,0,4,0,0,0,1,0,0,0,0,0)+bytes(4)+struct.pack('<HH',0,1)
        result=self.inspect(data,'3ds');self.assertFalse(result['compiled']);self.assertFalse(result['gameplay_tested'])
        self.assertEqual(result['image']['metadata']['relocation_records'],1)
        for bad in (data[:-1],data[:-2]+b'\x02\x00',data[:4]+b'\x40\x00'+data[6:]):
            with self.assertRaises(ValueError):read_3dsx(bad)

    def test_wiiu_zlib_sections_bounds_and_output_budget(self):
        result=self.inspect(rpx(),'wiiu');self.assertEqual(result['image']['entry'],0x2000000)
        self.assertEqual(result['image']['metadata']['compressed_sections'],1)
        for bad in (rpx()[:-1],rpx(bytes(10000)),rpx(declared=0x40000001)):
            with self.assertRaises(ValueError):read_rpx(bad)
        data=rpx();struct.pack_into('>H',data,48,3);data[132:172]=data[92:132]
        with self.assertRaisesRegex(ValueError,'Overlapping'):read_rpx(data)

    def test_vita_thumb_and_sce_metadata_ps4_cpu_and_address_bounds(self):
        result=self.inspect(sony_elf(True,thumb=True),'vita');self.assertTrue(result['image']['metadata']['thumb_entry'])
        result=self.inspect(sony_elf(True,kind=0xfe04),'vita');self.assertIsNone(result['image']['entry'])
        self.assertIn('sce_entry_field',result['image']['metadata'])
        self.assertEqual(self.inspect(sony_elf(kind=0xfe10),'ps4')['image']['architecture'],'x86_64')
        for raw,platform in ((sony_elf(True),'ps4'),(sony_elf(),'vita'),(b'\x4f\x15\x3d\x1d'+bytes(300),'ps4')):
            with self.assertRaises(ValueError):self.inspect(raw,platform)
        data=sony_elf();struct.pack_into('<Q',data,80,2**64-1)
        with self.assertRaisesRegex(ValueError,'mapping'):self.inspect(data,'ps4')


if __name__=='__main__':unittest.main()

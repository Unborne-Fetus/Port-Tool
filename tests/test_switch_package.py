import hashlib
import json
import os
import re
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
from types import SimpleNamespace

from porttool.switch_package import View,members,nca_filesystems
from porttool.switch_arm64 import recover,build
from porttool.switch_romfs import read_romfs
from porttool.projects import Workspace
from porttool.operations import perform
from test_switch_nso import graphics_fixture
from switch_package_fixture import directory,program_nca,package
from switch_romfs_fixture import pack_romfs


def view(raw):return View(lambda offset,size:raw[offset:offset+size],len(raw))


class SwitchPackageTests(unittest.TestCase):
    @unittest.skipUnless(os.name=='nt' and os.environ.get('PORTTOOL_TEST_HACTOOL'),'opt-in local Windows extractor integration required')
    def test_real_extractor_decrypts_own_fixture_keys_and_imports_romfs(self):
        with tempfile.TemporaryDirectory() as temporary:
            root=Path(temporary);module,elf=graphics_fixture(root,7,romfs=True);keys=root/'ephemeral.keys'
            source=root/'encrypted.nsp';source.write_bytes(package(module.read_bytes(),'nsp',pack_romfs({'pixels/colour.bin':b'\0\xff\0\xff'}),keyset=keys))
            try:result=recover(source,elf,root/'port',nca_tool=Path(os.environ['PORTTOOL_TEST_HACTOOL']),keyset=keys)
            except ValueError:
                # Only this hermetic test owns the input and all keys. Emit
                # error lines with all long hexadecimal values removed, never
                # the extractor's verbose key or decrypted-header dump.
                from porttool.switch_package import choose
                _,items=members(view(source.read_bytes()));_,nca=choose(items,None)
                path=root/'diagnostic.nca';path.write_bytes(nca.read(0,nca.size))
                run=subprocess.run([os.environ['PORTTOOL_TEST_HACTOOL'],'-t','nca','-k',str(keys),str(path)],capture_output=True,text=True,timeout=30)
                lines=[line for line in (run.stdout+run.stderr).splitlines() if any(word in line.lower() for word in ('error','invalid','failed')) and 'key' not in line.lower()]
                safe=re.sub(r'[0-9a-fA-F]{16,}','[redacted]','\n'.join(lines))[:600]
                raise AssertionError('Hermetic extractor failed with sanitized diagnostics\n'+safe) from None
            self.assertEqual(result['status'],'recovered');self.assertEqual(result['romfs']['files'],1)
            self.assertNotIn(str(keys),json.dumps(result))
    def test_plaintext_program_pfs_and_ivfc_layers_checked(self):
        raw=program_nca(b'NSO0'+bytes(300),pack_romfs({'one':b'payload'}))
        files,assets=nca_filesystems(view(raw));self.assertEqual(files['main'].read(0,4),b'NSO0')
        self.assertEqual(read_romfs(assets.read(0,assets.size)),[{'path':'one','data':b'payload'}])
        for mutation in ('section-header','pfs-data','romfs-data','declared-size'):
            bad=bytearray(raw)
            if mutation=='section-header':bad[0x420]^=1
            elif mutation=='pfs-data':bad[0xc00+512+70]^=1
            elif mutation=='romfs-data':bad[-1]=1 # padding excluded from file layer is not interpreted
            else:struct.pack_into('<Q',bad,0x208,len(raw)+512)
            if mutation=='romfs-data':
                # Mutate the authenticated last-level content, not sector padding.
                start=struct.unpack_from('<I',raw,0x250)[0]*512
                offset=struct.unpack_from('<Q',raw,0x400+512+24+5*24)[0]
                bad[start+offset+80]^=1
            with self.subTest(mutation=mutation),self.assertRaisesRegex(ValueError,'hash|size'):nca_filesystems(view(bytes(bad)))

    def test_xci_hashes_program_ambiguity_and_container_bounds(self):
        raw=package(b'NSO0'+bytes(300),'xci');kind,entries=members(view(raw))
        self.assertEqual(kind,'switch-xci');self.assertIn('secure/program.nca',entries)
        # HFS0 authenticates its declared prefix, not arbitrary sector padding.
        for offset in (0x140,raw.index(b'NCA3')-0x200+1):
            bad=bytearray(raw);bad[offset]^=1
            with self.assertRaisesRegex(ValueError,'hash'):members(view(bytes(bad)))
        raw=directory([('one',b'NSO0'+bytes(300)),('two',b'NSO0'+bytes(300))])[0]
        with tempfile.TemporaryDirectory() as temporary:
            root=Path(temporary);source=root/'input';source.write_bytes(raw)
            with self.assertRaisesRegex(ValueError,'unique'):recover(source,root/'no.elf',root/'out')
            self.assertFalse((root/'out').exists())

    @unittest.skipUnless(shutil.which('cc') or shutil.which('clang'),'native C compiler required')
    def test_nsp_and_xci_recover_compile_render_input_and_project_route(self):
        for kind in ('nsp','xci'):
            with self.subTest(kind=kind),tempfile.TemporaryDirectory() as temporary:
                root=Path(temporary);nso,elf=graphics_fixture(root,7,romfs=True);source=root/('input.'+kind)
                source.write_bytes(package(nso.read_bytes(),kind,pack_romfs({'pixels/colour.bin':b'\0\xff\0\xff'})))
                out=root/'port';report=recover(source,elf,out)
                self.assertEqual(report['input_format'],'switch-'+kind);self.assertEqual(report['input_sha256'],hashlib.sha256(source.read_bytes()).hexdigest())
                self.assertEqual(report['romfs']['files'],1);self.assertFalse(report['gameplay_tested'])
                self.assertFalse(report['package']['retail_compatibility']);built=build(out,'headless')
                trace=root/'trace.jsonl';inputs=root/'inputs';inputs.write_text('0 0\n2 1\n')
                subprocess.run([built['output'],'--frames','4','--fast','--input',str(inputs),'--trace',str(trace),
                                '--data-dir',str(root/'saves')],check=True,capture_output=True,text=True,timeout=30)
                frames=[json.loads(line) for line in trace.read_text().splitlines()]
                self.assertTrue(any(f['green']==1 and f['buttons']==0 for f in frames))
                self.assertTrue(any(f['red']==1 and f['buttons']==1 for f in frames))
                project=Workspace(root/'workspace').create(source);project.configure({'symbols_file':str(elf)})
                self.assertFalse(perform(project,'recover')['playable'])
                self.assertEqual(project.report()['blockers'][0]['status'],'resolved')

    def test_encrypted_content_has_no_implicit_key_search_or_partial_recovery(self):
        with tempfile.TemporaryDirectory() as temporary:
            root=Path(temporary);source=root/'encrypted.nsp'
            source.write_bytes(directory([('program.nca',bytes(4096))])[0])
            with self.assertRaisesRegex(ValueError,'local|keyset'):recover(source,root/'no.elf',root/'out')
            self.assertFalse((root/'out').exists())

    def test_configured_local_extractor_keeps_keyset_and_output_out_of_reports(self):
        with tempfile.TemporaryDirectory() as temporary:
            root=Path(temporary);module,elf=graphics_fixture(root,7);source=root/'encrypted.nsp'
            source.write_bytes(directory([('program.nca',bytes(4096))])[0])
            keys=root/'private.keys';keys.write_text('credential-placeholder-never-export')
            def extract(command,**kwargs):
                self.assertEqual(kwargs['stdout'],subprocess.DEVNULL);self.assertEqual(kwargs['stderr'],subprocess.DEVNULL)
                self.assertIn(str(keys.resolve()),command)
                self.assertFalse(any(keys.read_text() in argument for argument in command))
                target=Path(next(arg.split('=',1)[1] for arg in command if arg.startswith('--exefsdir=')))
                (target/'main').write_bytes(module.read_bytes())
                return SimpleNamespace(returncode=0)
            with patch('porttool.switch_package.subprocess.run',side_effect=extract):
                result=recover(source,elf,root/'out',nca_tool=Path(sys.executable),keyset=keys)
            text=json.dumps(result)
            self.assertNotIn(str(keys),text);self.assertNotIn(keys.read_text(),text)
            self.assertFalse(result['package']['keys_exported']);self.assertFalse(result['package']['retail_compatibility'])
            self.assertEqual(result['status'],'recovered')
            previous=(root/'out/program.inc').read_bytes()
            source.write_bytes(package(b'NSO0'+bytes(300),'nsp'))
            data=bytearray(source.read_bytes());data[data.index(b'NCA3')+0x220]^=1;source.write_bytes(data)
            with self.assertRaises(ValueError):recover(source,root/'no.elf',root/'out')
            self.assertEqual((root/'out/program.inc').read_bytes(),previous)


if __name__=='__main__':unittest.main()

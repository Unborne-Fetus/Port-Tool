import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from porttool.exchange import make_outgoing,import_review,review_file,read_file,validate_files
from porttool.projects import Workspace
from fixtures import dol


class ExchangeTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name);source=self.root/'input.dol';source.write_bytes(dol())
        self.project=Workspace(self.root/'work').create(source)
    def tearDown(self):self.temp.cleanup()
    def file(self,path,text):return {'path':path,'content':text,'sha256':hashlib.sha256(text.encode()).hexdigest()}
    def reply(self):
        p=make_outgoing(self.project);p.update(direction='to-local',handoff=None,messages=[{'author':'codebot','text':'Review this proposal and run the named tests separately.'}],files=[self.file('native/fix.patch','--- a/source.c\n+++ b/source.c\n@@ -1 +1 @@\n-old\n+new\n')]);return p

    def test_round_trip_preserves_selected_bytes_and_never_applies_or_executes(self):
        source=self.root/'source.c';source.write_text('ORIGINAL\n')
        outgoing=make_outgoing(self.project,messages=[{'author':'user','text':'Please inspect one issue.'}],files=[self.file('src/source.c',source.read_text())])
        self.assertEqual(outgoing['files'][0]['content'],'ORIGINAL\n')
        reply=self.reply()
        with patch('subprocess.Popen') as popen,patch('subprocess.run') as run:
            result=import_review(self.project,reply);popen.assert_not_called();run.assert_not_called()
        self.assertTrue(result['review_only']);self.assertEqual(source.read_text(),'ORIGINAL\n')
        self.assertEqual(review_file(self.project,result['id'],0)['content'],reply['files'][0]['content'])
        self.assertIn('exchange/inbox',result['directory'].replace('\\','/'))

    def test_credentials_roms_saves_and_unsafe_names_are_refused(self):
        for path,text in [('game.z64','abc'),('game.sav','abc'),('save.json','{}'),('.env','TOKEN=value'),('project.local.json','{}'),('../fix.patch','diff'),('/fix.patch','diff'),('private.pem','text'),('settings.txt','api_key="abcdefghijk123"')]:
            with self.subTest(path=path),self.assertRaises(ValueError):validate_files([self.file(path,text)])
        with self.assertRaises(ValueError):validate_files([self.file('source.c','binary\0data')])
        record=self.file('source.c','okay');record['sha256']='0'*64
        with self.assertRaises(ValueError):validate_files([record])

    def test_wrong_project_and_non_review_reply_are_refused_without_writes(self):
        for key,value in [('project_id','f'*24),('source_sha256','f'*64),('policy',{'review_only':False})]:
            reply=self.reply();reply[key]=value
            with self.assertRaises(ValueError):import_review(self.project,reply)
        self.assertFalse((self.project.root/'exchange/inbox').exists())

    def test_patch_content_is_not_interpreted_and_duplicate_import_cannot_overwrite(self):
        reply=self.reply();reply['files']=[self.file('fix.patch','diff --git a/../../outside b/../../outside\n+this is text, not an executed command\n')]
        result=import_review(self.project,reply)
        self.assertFalse((self.root/'outside').exists());self.assertTrue(result['review_only'])
        with self.assertRaisesRegex(ValueError,'already been imported'):import_review(self.project,reply)

if __name__=='__main__':unittest.main()

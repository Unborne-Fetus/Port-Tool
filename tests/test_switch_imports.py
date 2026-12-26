import json
from pathlib import Path
import struct
import tempfile
import threading
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from porttool.formats import probe
from porttool.projects import Workspace
from porttool.server import check_import_size, make_server
from test_switch_container import directory, make_xci


class SwitchImports(unittest.TestCase):
    def test_size_and_capacity(self):
        with patch('porttool.server.shutil.disk_usage') as disk:
            disk.return_value.free = 33 << 30
            check_import_size('.', 32 << 30)
            for size in (0, (32 << 30) + 1):
                with self.assertRaisesRegex(ValueError, '32 GiB'):
                    check_import_size('.', size)
            disk.return_value.free = 17 << 30
            with self.assertRaisesRegex(ValueError, 'space'):
                check_import_size('.', 17 << 30)

    def test_large_member_without_reading_payload(self):
        header = bytearray(directory(b'PFS0', [('large.nca', b'')])[0])
        size = 21 << 30
        struct.pack_into('<Q', header, 24, size)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'large.nsp'
            with path.open('wb') as stream:
                stream.write(header)
                stream.truncate(len(header) + size)
            self.assertFalse(probe(path).metadata['playable'])

    def test_import_valid_invalid_valid(self):
        with tempfile.TemporaryDirectory() as tmp:
            work = Workspace(tmp)
            with make_server(work) as server:
                threading.Thread(target=server.serve_forever, daemon=True).start()
                def send(data):
                    req = Request(f'http://127.0.0.1:{server.server_port}/api/input?filename=test.bin',
                                  data=data, headers={'X-Port-Tool-Token':server.session_token})
                    with urlopen(req, timeout=10) as response:
                        return json.load(response)
                try:
                    members = [('test.nca', b'test')]
                    self.assertEqual(send(directory(b'PFS0', members)[0])['format'], 'switch-nsp')
                    with self.assertRaises(HTTPError) as err:
                        send(b'PFS0')
                    self.assertEqual(err.exception.code, 400)
                    payload = make_xci([('secure', directory(b'HFS0', members)[0])])
                    self.assertEqual(send(payload)['format'], 'switch-xci')
                    self.assertEqual(len(work.list()), 2)
                    self.assertEqual(len(list((Path(tmp)/'.inputs').iterdir())), 2)
                finally:
                    server.shutdown()

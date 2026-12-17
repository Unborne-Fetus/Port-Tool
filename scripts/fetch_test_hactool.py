"""Fetch a hash-pinned upstream Windows tool for opt-in CI integration tests.

The application never downloads this dependency or searches for keys. This
helper is used only by the explicit hermetic encrypted-fixture verification.
"""
import argparse
import hashlib
import io
from pathlib import Path
import urllib.request
import zipfile

URL='https://github.com/SciresM/hactool/releases/download/1.4.0/hactool-1.4.0-win.zip'
SHA256='36e9a221c8a7949c86ada9388eb703c90663aedfe9f65b6032429614c5e1abe8'


def fetch(root):
    root=Path(root);root.mkdir(parents=True,exist_ok=True)
    archive=urllib.request.urlopen(URL,timeout=60).read(1024*1024)
    if hashlib.sha256(archive).hexdigest()!=SHA256:raise ValueError('Test extractor archive checksum mismatch')
    with zipfile.ZipFile(io.BytesIO(archive)) as source:
        if source.namelist()!=['hactool.exe'] or source.getinfo('hactool.exe').file_size>4*1024*1024:
            raise ValueError('Unexpected extractor archive members')
        executable=root/'hactool.exe';executable.write_bytes(source.read('hactool.exe'))
    return executable


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('output',type=Path)
    print(fetch(parser.parse_args().output))

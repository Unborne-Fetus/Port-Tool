"""Read the Site's real return packet with the local importer; assert no apply."""
import json
import os
from pathlib import Path
import tempfile
from unittest.mock import patch
from porttool.projects import Workspace
from porttool.exchange import import_review,review_file

base=Path(os.environ.get('PORTTOOL_EXCHANGE_ARTIFACTS','test-results'))
reply=json.loads((base/'returned.exchange.porttool.json').read_text())
with tempfile.TemporaryDirectory() as temp:
    root=Path(temp);source=root/'input.dol';source.write_bytes((base/'synthetic-source.dol').read_bytes())
    project=Workspace(root/'work').create(source);original=root/'sample.c';original.write_text('UNCHANGED\n')
    with patch('subprocess.Popen') as popen,patch('subprocess.run') as run:
        result=import_review(project,reply);popen.assert_not_called();run.assert_not_called()
    assert original.read_text()=='UNCHANGED\n'
    assert review_file(project,result['id'],0)['content']==reply['files'][0]['content']
    assert result['review_only'] is True
print('Local export → Site message/file bundle → Site return → local review-only import passed.')

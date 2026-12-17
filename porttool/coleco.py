"""A BIOS-free ColecoVision cartridge route using the existing Z80 compiler."""
import hashlib
import json
from pathlib import Path
import tempfile


def cartridge(data,entry=None):
    if len(data) not in (8192,16384,32768) or data[:2] not in (b'\x55\xaa',b'\xaa\x55'):
        raise ValueError('Expected an 8, 16 or 32 KiB fixed ColecoVision cartridge header')
    if entry is None:entry=int.from_bytes(data[10:12],'little')
    if type(entry)!=int or not 0x8000<=entry<0x8000+len(data):
        raise ValueError('ColecoVision entry must be file-backed cartridge code')
    return entry


def recover_coleco(source,output,expected_sha256,profile):
    from .homebrew import TEMPLATES,_stage
    from .z80c import emit_z80
    if not isinstance(profile,dict) or set(profile)-{'platform','entry','targets','halt_resumes'}:
        raise ValueError('Expected a reviewed ColecoVision cartridge profile')
    data=Path(source).read_bytes();digest=hashlib.sha256(data).hexdigest()
    if expected_sha256!=digest:raise ValueError('ColecoVision cartridge SHA-256 mismatch')
    entry=cartridge(data,profile.get('entry'))
    targets=profile.get('targets',[])
    if not isinstance(targets,list) or len(targets)>31 or any(type(a)!=int or not 0x8000<=a<0x8000+len(data) for a in targets):
        raise ValueError('Review at most 31 extra file-backed ColecoVision roots')
    # The shared compiler requires a hash-bound chip map and rejects every
    # unresolved edge. Only cartridge bytes are mapped as executable.
    with tempfile.TemporaryDirectory() as temporary:
        directory=Path(temporary);memory=bytearray(65536);memory[0x8000:0x8000+len(data)]=data
        (directory/'cpu-z80.bin').write_bytes(memory)
        (directory/'chip-map.json').write_text(json.dumps({'schema':'porttool.arcade-z80-map/1','cpus':[
            {'cpu':'z80','sha256':hashlib.sha256(memory).hexdigest(),'mapped_ranges':[[32768,32768+len(data)]]}]}))
        path=directory/'translated.c'
        report=emit_z80(directory,'z80',[entry]+targets,path,halt_resumes=profile.get('halt_resumes',[]))
        if report['unsupported_sites'] or report['unresolved_flow']:
            raise ValueError('ColecoVision recovery requires additional static code roots or a BIOS service adapter')
        translated=path.read_text()
    runtime=(TEMPLATES/'coleco.c').read_text().replace('@ENTRY@',str(entry)).replace('@CPU@',translated)
    exports=(TEMPLATES/'exports.c').read_text().replace('@INIT@','initialize();').replace('@STEP@','if(!frame(&machine.cpu[0]))return 0;')
    combined=('/* PORTTOOL_PRIVATE_GAME_DATA: embedded local input; do not exchange. */\n'
              '#define PLATFORM 16\n#define IMAGE_COUNT 1\n'+(TEMPLATES/'core.h').read_text()
              +'static const uint8_t image_0[]={'+','.join(map(str,data))+'};\n'+runtime+'\n'+exports)
    metadata=dict(name='z80',architecture='z80',entry=entry,instructions=report['translated_sites'],cpu_interpreter=False)
    return _stage(output,digest,combined,'colecovision',[metadata],{},'entry')

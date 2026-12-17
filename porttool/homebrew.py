"""Local static callback ports. Each build describes its narrow hardware scope.

There is no universal console compatibility claim here. Reviewed callback roots
are an explicit alternative to a boot environment, not an inferred game profile.
"""
import base64
import hashlib
import json
import os
import re
from pathlib import Path
import shutil
import subprocess
import struct
import tempfile
import zipfile

from .nds import load_nds
from .static_callback import Translator

TEMPLATES = Path(__file__).with_name('templates')/'portable'
PLATFORMS = {'nds':1,'ps1':2,'genesis':3,'sega-cd':4,'neogeo':5,'sega-32x':6,'saturn':7,'dreamcast':8,'ps2':9,'psp':10,'pce':11,'gb':12}
SERVICES={'psp':{'sceCtrl:1f803938':1,'sceDisplay:289d82fe':2,'sceAudio:5ec81c55':3,'sceAudio:13f592bc':4},
          'ps2':{'ps2sdk:padRead':5}}


def read_input(data, profile, source=None):
    platform = profile.get('platform')
    if platform not in PLATFORMS:
        raise ValueError('No playable callback hardware adapter for this platform')
    if platform == 'nds':
        cpus = load_nds(data)
        return cpus, 0x02000000, False
    if platform=='genesis':
        if len(data)<0x204 or not data[0x100:0x110].startswith((b'SEGA GENESIS',b'SEGA MEGA DRIVE',b'SEGA MEGADRIVE')):
            raise ValueError('Expected a raw Genesis cartridge header')
        entry=int.from_bytes(data[4:8],'big')
        return [dict(name='m68000',architecture='m68k',address=0,entry=entry,data=data,size=len(data))],0x00ff0000,True
    if platform=='sega-cd':
        if len(data)<32768 or len(data)%2048 or data[:16]!=b'SEGADISCSYSTEM  ':
            raise ValueError('This callback route needs a cooked Sega CD Mode 1 data track')
        maps=profile.get('mapping')
        if not isinstance(maps,dict) or set(maps)!={'ip','sp'}:
            raise ValueError('Review explicit IP and SP load addresses and entries; disc fields are not RAM addresses')
        cpus=[];spans=[]
        for name,off in (('ip',0x30),('sp',0x40)):
            offset,size=struct.unpack_from('>2I',data,off);mapping=maps[name]
            if not isinstance(mapping,dict) or set(mapping)!={'address','entry'} or any(type(v) is not int for v in mapping.values()):
                raise ValueError('Each Sega CD mapping requires numeric address/entry')
            address,entry=mapping['address'],mapping['entry']
            allowed=(0xff0000<=address<address+size<=0x1000000) if name=='ip' else (0x6000<=address<address+size<=0x80000)
            if (offset<0x800 or offset%2048 or size<2 or size%2 or offset+size>32768 or not allowed or entry%2
                    or not address<=entry<=address+size-2 or any(max(offset,a)<min(offset+size,b) for a,b in spans)):
                raise ValueError('Invalid reviewed Sega CD boot-record mapping')
            spans.append((offset,offset+size));cpus.append(dict(name=name,architecture='m68k',address=address,entry=entry,data=data[offset:offset+size],size=size,stack=0x07ff00 if name=='sp' else 0xffff00))
        return cpus,0xff0000,True
    if platform=='neogeo':
        from .neogeo import load_fixed_program
        raw,meta=load_fixed_program(Path(source),profile.get('program'))
        if meta['reviewed_entry'] is None:raise ValueError('Neo Geo callback entry must be explicitly reviewed')
        fixed=profile.get('fixed')
        if not isinstance(fixed,dict) or set(fixed)!={'member','size','sha256'} or type(fixed['size']) is not int or not 32<=fixed['size']<=0x20000 or fixed['size']%32:
            raise ValueError('Review a small unbanked S-ROM asset and exact SHA-256')
        with zipfile.ZipFile(source) as z:
            hits=[i for i in z.infolist() if i.filename==fixed['member']]
            if len(hits)!=1 or hits[0].file_size!=fixed['size']:raise ValueError('S-ROM member is ambiguous or wrong size')
            with z.open(hits[0]) as stream:asset=stream.read(fixed['size']+1)
        if hashlib.sha256(asset).hexdigest()!=fixed['sha256']:raise ValueError('S-ROM SHA-256 mismatch')
        return [dict(name='m68000',architecture='m68k',address=0,entry=meta['reviewed_entry'],data=raw,size=len(raw),asset=asset)],0x100000,True
    if platform=='sega-32x':
        if len(data)<0x400 or data[0x100:0x110].rstrip(b' \0') not in (b'SEGA 32X',b'SEGA MARS'):
            raise ValueError('Expected a raw 32X cartridge and module header')
        offset,address,size,entry=struct.unpack_from('>4I',data,0x3d4)
        if (offset<0x400 or offset+size>len(data) or not 4<=size<=65536 or (offset|address|size|entry)&3
                or not 0x06000000<=address<address+size<=0x06040000 or not address<=entry<address+size):
            raise ValueError('Invalid 32X master SH2 module mapping')
        # Slave SH2 is explicitly idle in this callback route, never interpreted.
        if struct.unpack_from('>I',data,0x3e4)[0]!=0:
            raise ValueError('A second active SH2 requires a separate reviewed scheduler')
        return [dict(name='m68000',architecture='m68k',address=0,entry=int.from_bytes(data[4:8],'big'),data=data,size=len(data)),
                dict(name='master-sh2',architecture='sh2',address=address,entry=entry,data=data[offset:offset+size],size=size)],0x00ff0000,True
    if platform=='dreamcast':
        from .dreamcast import load_elf
        raw,off,meta=load_elf(data)
        return [dict(name='sh4',architecture='sh4',address=meta['segment_address'],entry=meta['entry_address'],data=raw,size=len(raw))],0x8c000000,False
    if platform=='saturn':
        if len(data)<84 or data[:7]!=b'\x7fELF\x01\x02\x01':
            raise ValueError('Expected a fixed big-endian SH2 ELF')
        kind,machine,version,entry,phoff,shoff,flags,eh,phsz,phnum,_,shnum,_=struct.unpack_from('>HHIIIIIHHHHHH',data,16)
        if (kind,machine,version,flags,eh,phsz,phnum,shoff,shnum)!=(2,42,1,2,52,32,1,0,0) or phoff<52 or phoff+32>len(data):
            raise ValueError('Expected one stripped static SH2 ELF segment')
        ptype,offset,address,physical,size,memsz,perms,align=struct.unpack_from('>8I',data,phoff)
        if (ptype!=1 or perms!=5 or physical not in (0,address) or not 4<=size==memsz<=65536 or offset+size>len(data)
                or not 0x06000000<=address<address+size<=0x06100000 or not address<=entry<=address+size-2
                or (address|entry|offset|size)&1 or align not in (0,1,2,4)):
            raise ValueError('Invalid Saturn callback ELF load mapping')
        return [dict(name='sh2',architecture='sh2',address=address,entry=entry,data=data[offset:offset+size],size=size)],0x06000000,True
    if platform=='ps2':
        from .ps2_r5900 import load_r5900_fixed_entry
        address,entry,raw=load_r5900_fixed_entry(data)
        return [dict(name='ee',architecture='mips',address=address,entry=entry,data=raw,size=len(raw))],0x00100000,False
    if platform=='psp':
        from .psp_fixed import load_psp_fixed_elf
        entry,segments=load_psp_fixed_elf(data)
        if len(segments)!=1 or segments[0][2]!=5:
            raise ValueError('This callback player supports one fixed PSP text/literal segment; separate initial data needs review')
        address,size,_,raw=segments[0]
        if not 0x08800000<=address<address+size<=0x08c00000:
            raise ValueError('PSP callback mapping is outside the granted 4 MiB RAM window')
        return [dict(name='allegrex',architecture='mips',address=address,entry=entry,data=raw,size=len(raw))],0x08800000,False
    if platform=='pce':
        if len(data)!=8192:raise ValueError('This callback route supports one unbanked 8 KiB HuCard only; use the pinned SDK backend for larger reviewed inputs')
        entry=int.from_bytes(data[-2:],'little')
        if not 0xe000<=entry<0xfff0:raise ValueError('Invalid HuCard reset/callback entry')
        return [dict(name='huc6280',architecture='huc6280',address=0xe000,entry=entry,data=data,size=len(data))],0x2000,False
    from .sony_retro import probe_sony_executable
    meta = probe_sony_executable(data)
    if not meta or not meta.get('valid') or meta['platform'] != 'ps1':
        raise ValueError('Expected a validated PS-X EXE')
    return [dict(name='r3000a',architecture='mips',address=meta['load_address'],
                 entry=meta['entry'],data=data[2048:2048+meta['load_size']],size=meta['load_size'])],0x80000000,False


def recover(source, output, expected_sha256, profile):
    source, output = Path(source), Path(output).absolute()
    if source.stat().st_size > 32*1024*1024:
        raise ValueError('Homebrew input exceeds 32 MiB')
    data = source.read_bytes()
    digest = hashlib.sha256(data).hexdigest()
    if expected_sha256 != digest:
        raise ValueError('Input SHA-256 does not match the reviewed homebrew input')
    if isinstance(profile,dict) and profile.get('platform') in ('atari2600','atari5200','atari7800'):
        from .early_atari import recover_atari
        return recover_atari(source,output,expected_sha256,profile)
    if isinstance(profile,dict) and profile.get('platform')=='colecovision':
        from .coleco import recover_coleco
        return recover_coleco(source,output,expected_sha256,profile)
    if isinstance(profile,dict) and profile.get('platform')=='gb':
        from .gb_static import compile_cart
        blocks,processor=compile_cart(data,profile)
        mask=sum(1<<((i-64)//8) for i in set(processor['interrupts']))
        runtime=(TEMPLATES/'dmg.c').read_text().replace('@BLOCKS@',blocks).replace('@IRQ_MASK@',str(mask))
        exports=(TEMPLATES/'exports.c').read_text().replace('@INIT@','initialize();').replace('@STEP@','if(!frame(&machine.cpu[0]))return 0;')
        combined=('/* PORTTOOL_PRIVATE_GAME_DATA: embedded local input; do not exchange. */\n'
                  '#define PLATFORM 12\n#define IMAGE_COUNT 1\n'
                  +(TEMPLATES/'core.h').read_text()
                  +'static const uint8_t image_0[]={'+','.join(map(str,data))+'};\n'+runtime+'\n'+exports)
        return _stage(output,digest,combined,'gb',[processor],{},'entry')
    if not isinstance(profile,dict) or set(profile)-{'platform','callbacks','mapping','program','fixed','services','execution'}:
        raise ValueError('Expected a reviewed platform/callback profile')
    cpus, ram_base, big = read_input(data,profile,source)
    execution=profile.get('execution','entry' if profile['platform']=='nds' else 'callbacks')
    if execution not in ('entry','callbacks') or execution=='entry' and profile['platform'] not in ('nds','genesis'):
        raise ValueError('Resumable guest-entry execution is currently supported only for DS and Genesis')
    callbacks = profile.get('callbacks',{})
    if not isinstance(callbacks,dict) or set(callbacks)-{c['name'] for c in cpus}:
        raise ValueError('Unknown processor in reviewed callback roots')
    code = []
    reports = []
    services={}
    reviewed_services=profile.get('services',{})
    if not isinstance(reviewed_services,dict) or len(reviewed_services)>8:
        raise ValueError('At most eight explicitly reviewed firmware/SDK bindings are allowed')
    for address,name in reviewed_services.items():
        if name not in SERVICES.get(profile['platform'],{}):raise ValueError('Unsupported platform service ABI')
        try:va=int(address,0)
        except (ValueError,TypeError):raise ValueError('Service keys must be numeric address strings') from None
        c=cpus[0];off=va-c['address']
        if va%4 or off<0 or c['data'][off:off+8]!=bytes.fromhex('0800e00300000000'):
            raise ValueError('Binding must name an explicitly reviewed file-backed return stub')
        services[va]=SERVICES[profile['platform']][name]
    for i,cpu in enumerate(cpus):
        cfg = callbacks.get(cpu['name'],{})
        if not isinstance(cfg,dict) or set(cfg)-{'entry','frame'}:
            raise ValueError('Callback roots accept only numeric entry/frame addresses')
        entry = cfg.get('entry',cpu['entry'])
        frame = cfg.get('frame')
        if type(entry) is not int or frame is not None and type(frame) is not int:
            raise ValueError('Callback addresses must be integers')
        roots = [entry] + ([frame] if frame is not None else [])
        if any(root in services for root in roots):raise ValueError('A service stub cannot be a game root')
        generated,report = Translator(cpu['data'],cpu['address'],cpu['architecture'],roots,services=services).translate(f'run_{i}')
        code.append(generated)
        reports.append(dict(name=cpu['name'],entry=entry,frame=frame,**report))
    defines = '/* PORTTOOL_PRIVATE_GAME_DATA: embedded local input; do not exchange. */\n'+f'#define PLATFORM {PLATFORMS[profile["platform"]]}\n#define ENTRY_PROGRAM {int(execution=="entry")}\n#define RAM_BASE {ram_base}u\n#define BIG_ENDIAN_GUEST {int(big)}\n#define IMAGE_COUNT {len(cpus)}\n'
    images = []
    for i,c in enumerate(cpus):
        images.append(f'static const unsigned char image_{i}[]={{'+','.join(str(b) for b in c['data'])+'};')
        if 'asset' in c:images.append('static const unsigned char fixed_asset[]={'+','.join(str(b) for b in c['asset'])+'};')
    images.append('static const struct {uint32_t base,size;const unsigned char*data;} images[]={' +
                  ','.join(f'{{{c["address"]}u,{len(c["data"])}u,image_{i}}}' for i,c in enumerate(cpus))+'};')
    dispatch = []
    init = []
    if profile['platform']=='neogeo':init.append('bytes_copy(machine.vram+0x80000,fixed_asset,sizeof fixed_asset);')
    for i,c in enumerate(reports):
        arch=cpus[i]['architecture']
        sp=13 if arch=='arm' else 29 if arch=='mips' else 3 if arch=='huc6280' else 15
        stack_address=str(cpus[i]['stack'])+'u' if 'stack' in cpus[i] else 'RAM_BASE+RAM_SPAN-256u'
        init.append(f'machine.cpu[{i}].pc={c["entry"]}u;machine.cpu[{i}].id={i};machine.cpu[{i}].r[{sp}]={stack_address};')
        # Reverse DS processor order: ARM7 samples peripheral state before ARM9.
        reset = '' if c['frame'] is None else f'if(machine.frames)machine.cpu[{i}].pc={c["frame"]}u;'
        stack=f's->r[15]={stack_address};wr(s,(s->r[15]-=4u),4,0xffffffffu);' if cpus[i]['architecture']=='m68k' else ''
        if arch=='huc6280':stack='s->r[3]=253;hpush(s,255);hpush(s,254);'
        returns='s->r[14]=0xffffffffu;' if arch=='arm' else 's->r[31]=0xffffffffu;' if arch=='mips' else 's->pr=0xffffffffu;' if arch in ('sh2','sh4') else ''
        if execution=='entry':
            if c['frame'] is not None:raise ValueError('Resumable programs cannot replace the PC with a frame callback')
            init.append(f'{{Cpu*s=&machine.cpu[{i}];{returns}}}')
            returns=stack=reset=''
            if profile['platform']=='genesis':
                stack_top=int.from_bytes(data[:4],'big')&0xffffff
                if stack_top%2 or not 0xff0100<=stack_top<=0xfffffc:raise ValueError('Genesis reset stack is outside granted work RAM')
                init.append(f'machine.cpu[{i}].r[15]={stack_top}u;')
        block=f'{{Cpu*s=&machine.cpu[{i}];{reset}{stack}{returns}if(!run_{i}(s,200000u))return 0;}}'
        if profile['platform'] in ('nds','sega-cd'):dispatch.insert(0,block)
        else:dispatch.append(block)
    exports = (TEMPLATES/'exports.c').read_text().replace('@INIT@',''.join(init)).replace('@STEP@',''.join(dispatch))
    combined = defines+(TEMPLATES/'core.h').read_text()+'\n'+'\n'.join(images)+'\n'+(TEMPLATES/'machine.c').read_text()+'\n'+'\n'.join(code)+'\n'+exports
    return _stage(output,digest,combined,profile['platform'],reports,reviewed_services,execution)


def _stage(output,digest,combined,platform,reports,reviewed_services,execution):
    build_id=hashlib.sha256(combined.encode()+ (TEMPLATES/'native.c').read_bytes()+(TEMPLATES/'player.html').read_bytes()).hexdigest()
    combined=combined.replace('@BUILD_ID@',build_id)
    report=dict(schema='porttool.homebrew-recovery/1',platform=platform,input_sha256=digest,
                build_id=build_id,processors=reports,reviewed_services=reviewed_services,cpu_interpreter=False,status='recovered',
                analyzed=True,recovered=True,compiled=False,launched=False,gameplay_tested=False,
                boot_environment=False,execution_model='resumable guest entries' if execution=='entry' else 'reviewed frame callbacks',
                scope={'colecovision':'Fixed cartridge with reviewed BIOS-free entry, TMS9918 Graphics I/II and text/sprites, digital pad and simplified PSG',
                       'atari2600':'Fixed 2/4 KiB cartridge, documented 6502, TIA playfield/players, RIOT pad/timer, approximate pulse audio',
                       'atari5200':'Reviewed fixed 32 KiB cartridge entry, ANTIC E/F bitmap, GTIA palette, POKEY potentiometer input; no BIOS or interrupts',
                       'atari7800':'Fixed NTSC A78, MARIA 160A direct display lists and RIOT pad; no BIOS, DLI or expansion hardware',
                       'gb':'Fixed 32 KiB DMG cartridge, static interrupt roots, verified HRAM, frame-level LCD and pulse audio','nds':'Unencrypted ARM-only DS bitmap homebrew','ps1':'Reviewed PS1 frame callback, GP0 rectangles and digital pad','genesis':'Reviewed 68000 frame callback, Mode 5 tiles/sprites, digital pad and PSG',
                       'sega-32x':'Reviewed 68000 plus master SH2 callbacks, shared communication and direct-color line table; slave idle',
                       'sega-cd':'Explicitly mapped IP/SP callbacks, shared Word RAM, Genesis VDP/pad/PSG; no BIOS/disc streaming',
                       'neogeo':'Reviewed fixed P-ROM callback, cartridge FIX layer and digital pad; no C-ROM sprites or Z80/YM2610',
                       'saturn':'Reviewed single SH2 callback, VDP2 direct-color bitmap and one INTBACK digital pad',
                       'dreamcast':'Reviewed integer SH4 callback, PVR RGB565 framebuffer and one Maple condition DMA',
                       'ps2':'Reviewed low-32-bit EE callback, GIF A+D sprite DMA and explicit padRead ABI substitute; no IOP/VU',
                       'psp':'Reviewed fixed Allegrex callback, explicit display/control/PCM firmware ABI substitutes; no PRX boot or GE',
                       'pce':'Reviewed unbanked HuC6280 callback, VDC background tiles, VCE palette, one pad and PSG waveform channel'}[platform],
                limits=['Unsupported instructions/peripherals reject; no general game compatibility',
                        'No timing-accurate hardware, firmware, encryption, overlays or dynamic code',
                        'Saves are build-bound local host snapshots, not console save-file compatibility'])
    if platform=='gb':
        report['limits'].append('DMG mode only. No ROM remapping, link, accurate LCD access contention, wave/noise channels or sweep/envelopes.')
    if output.exists() or output.is_symlink():
        raise ValueError('Choose a new private recovery directory')
    output.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='.homebrew-',dir=output.parent) as temp:
        stage=Path(temp)/'port';stage.mkdir()
        (stage/'game.c').write_text(combined,encoding='utf-8',newline='\n')
        shutil.copyfile(TEMPLATES/'native.c',stage/'native.c')
        (stage/'recovery.json').write_text(json.dumps(report,indent=2)+'\n')
        stage.rename(output)
    return report


def build(directory,target='windows',compiler=None):
    root=Path(directory).resolve(strict=True)
    report=json.loads((root/'recovery.json').read_text())
    if report.get('schema')!='porttool.homebrew-recovery/1' or report.get('status')!='recovered':
        raise ValueError('Expected a recovered static homebrew directory')
    if target not in ('windows','headless','web','library'):
        raise ValueError('Unknown homebrew build target')
    cc=compiler or ('clang' if target=='web' or os.name=='nt' else 'cc')
    game_source=(root/'game.c').read_text(encoding='utf-8')
    native_source=(root/'native.c').read_text(encoding='utf-8')
    player_source=(TEMPLATES/'player.html').read_text(encoding='utf-8')
    old_id=report.get('build_id','')
    if not re.fullmatch('[0-9a-f]{64}',old_id) or game_source.count('"'+old_id+'"')!=2:
        raise ValueError('Keep both generated build-identity markers when editing local source')
    canonical=game_source.replace('"'+old_id+'"','"@BUILD_ID@"')
    build_id=hashlib.sha256((canonical+native_source+player_source).encode()).hexdigest()
    game_source=canonical.replace('@BUILD_ID@',build_id)
    source_hashes={name:hashlib.sha256(text.encode()).hexdigest() for name,text in [('game.c',game_source),('native.c',native_source),('player.html',player_source)]}
    # Every output is freshly linked, so a stale executable cannot pass a build.
    with tempfile.TemporaryDirectory(prefix='.compile-',dir=root) as temp:
        tmp=Path(temp)
        (tmp/'game.c').write_text(game_source,encoding='utf-8',newline='\n')
        (tmp/'native.c').write_text(native_source,encoding='utf-8',newline='\n')
        if target=='web':
            artifact=tmp/'game.wasm'
            exports=['init','step','width','height','pixels','pcm','audio_count','hash','save','load','state_size','error']
            command=[cc,'--target=wasm32','-std=c11','-O2','-fno-builtin','-nostdlib',str(tmp/'game.c'),'-o',str(artifact),
                     '-Wl,--no-entry','-Wl,--export-memory','-Wl,--initial-memory=16777216','-Wl,--max-memory=16777216']
            command += [f'-Wl,--export=pt_{name}' for name in exports]
        else:
            suffix='.dll' if os.name=='nt' else '.so'
            artifact=tmp/('game'+suffix if target=='library' else 'game.exe' if target=='windows' else 'game')
            command=[cc,'-std=c11','-O2',str(tmp/'native.c'),'-I',str(tmp),'-o',str(artifact)]
            if target=='library':command+=['-shared','-DPORTTOOL_LIBRARY']+([] if os.name=='nt' else ['-fPIC'])
            elif target=='windows':
                if os.name!='nt':raise ValueError('Windows builds must be verified on Windows; use the Windows workflow')
                command+=['-lgdi32','-luser32','-lwinmm']
            else:command+=['-DPORTTOOL_HEADLESS']
        run=subprocess.run(command,capture_output=True,text=True,timeout=120)
        if run.returncode or not artifact.is_file() or artifact.stat().st_size<8:
            raise ValueError('Static homebrew build failed: '+run.stderr[-3000:])
        destination=root/artifact.name
        if target=='web':
            if artifact.read_bytes()[:4]!=b'\0asm':raise ValueError('Compiler did not produce WebAssembly')
            html='<!-- PORTTOOL_PRIVATE_GAME_DATA: embedded local build; do not exchange. -->\n'+player_source.replace('@WASM@',base64.b64encode(artifact.read_bytes()).decode()).replace('@BUILD_ID@',build_id)
            (tmp/'index.html').write_text(html,encoding='utf-8')
            (tmp/'index.html').replace(root/'index.html')
        artifact.replace(destination)
        (tmp/'game.c').replace(root/'game.c')
    report['build_id']=build_id;report['source_hashes']=source_hashes
    (root/'recovery.json').write_text(json.dumps(report,indent=2)+'\n')
    result=dict(schema='porttool.homebrew-build/1',target=target,build_id=build_id,source_hashes=source_hashes,
                status='compiled',compiled=True,launched=False,gameplay_tested=False,
                artifact=destination.name,sha256=hashlib.sha256(destination.read_bytes()).hexdigest(),
                cpu_interpreter=False)
    (root/f'build-{target}.json').write_text(json.dumps(result,indent=2)+'\n')
    return result

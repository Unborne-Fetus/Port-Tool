"""Local NSP/XCI program selection with checked plaintext NCA filesystem views.

Nintendo signatures are not authenticated. Encrypted content can be handed to
an explicitly configured local hactool installation. No keys are downloaded,
printed or recorded. The result still needs the ARM64 compiler and host ABI.
"""
import hashlib
import json
from pathlib import Path
import os
import shutil
import struct
import subprocess
import tempfile

from .switch_container import _catalog,MAX_PARTITIONS
from .switch_romfs import MAX_IMAGE


class View:
    def __init__(self,read,size,offset=0):self._read,self.size,self.offset=read,size,offset
    def read(self,offset,size):
        if offset<0 or size<0 or offset+size>self.size:raise ValueError('Switch content range leaves its declared region')
        data=self._read(self.offset+offset,size)
        if len(data)!=size:raise ValueError('Switch content changed or was truncated')
        return data
    def sub(self,offset,size):
        if offset<0 or size<0 or offset+size>self.size:raise ValueError('Switch subregion leaves its parent')
        return View(self.read,size,offset)
    def digest(self,offset=0,size=None,padded=0):
        size=self.size-offset if size is None else size
        if offset<0 or size<0 or offset+size>self.size:raise ValueError('Invalid Switch hash extent')
        h=hashlib.sha256()
        for p in range(0,size,1024*1024):h.update(self.read(offset+p,min(1024*1024,size-p)))
        while padded>size:
            count=min(65536,padded-size);h.update(bytes(count));size+=count
        return h.digest()


def directory(view,magic,expected=None,limit=4096):
    entries=_catalog(view.read,0,view.size,magic,expected,limit)
    if magic==b'HFS0':
        for i,(_,offset,size) in enumerate(entries):
            row=view.read(16+i*64,64);hashed=struct.unpack_from('<I',row,20)[0]
            if any(row[24:32]):raise ValueError('Reserved HFS0 member metadata is nonzero')
            if hashed and view.digest(offset,hashed)!=row[32:64]:raise ValueError('HFS0 member hash mismatch')
    return {name:view.sub(offset,size) for name,offset,size in entries}


def members(view):
    prefix=view.read(0,min(512,view.size))
    if prefix[:4]==b'PFS0':return 'switch-nsp',directory(view,b'PFS0')
    if prefix[0x100:0x104]!=b'HEAD' or len(prefix)<0x160:raise ValueError('Expected a checked NSP or XCI distribution container')
    offset,size=struct.unpack_from('<QQ',prefix,0x130)
    if offset<512:raise ValueError('Invalid XCI root filesystem offset')
    root=view.sub(offset,view.size-offset)
    if any(prefix[0x140:0x160]) and root.digest(0,size)!=prefix[0x140:0x160]:raise ValueError('XCI root directory hash mismatch')
    partitions=directory(root,b'HFS0',size,MAX_PARTITIONS);result={}
    if not partitions or set(partitions)-{'secure','normal','update','logo'}:raise ValueError('Invalid XCI partition set')
    for partition in ('secure','normal'):
        if partition in partitions:
            for name,child in directory(partitions[partition],b'HFS0').items():result[partition+'/'+name]=child
    return 'switch-xci',result


def check_blocks(view,hashes,data_offset,data_size,block,padded=False):
    count=(data_size+block-1)//block
    if count*32>hashes.size:raise ValueError('Switch filesystem hash table is too short')
    for i in range(count):
        size=min(block,data_size-i*block)
        if view.digest(data_offset+i*block,size,block if padded else 0)!=hashes.read(i*32,32):
            raise ValueError('Switch filesystem content hash mismatch')


def nca_filesystems(view):
    header=view.read(0,0xc00)
    if header[0x200:0x204] not in (b'NCA2',b'NCA3'):raise ValueError('Encrypted NCA header needs an explicitly configured local extractor and keyset')
    if header[0x205]!=0:raise ValueError('Selected NCA is not Program content')
    if struct.unpack_from('<Q',header,0x208)[0]!=view.size:raise ValueError('NCA declared size does not match its container extent')
    sections=[];spans=[]
    for i in range(4):
        start,end=struct.unpack_from('<II',header,0x240+16*i)
        if not start and not end:continue
        if start<6 or start>=end:raise ValueError('Invalid NCA section media bounds')
        section=view.sub(start*512,(end-start)*512);spans.append((start,end))
        fs=header[0x400+i*512:0x600+i*512]
        if hashlib.sha256(fs).digest()!=header[0x280+i*32:0x2a0+i*32]:raise ValueError('NCA filesystem header hash mismatch')
        if fs[4]!=1:raise ValueError('Encrypted NCA section needs an explicitly configured local extractor and keyset')
        sections.append((section,fs))
    spans.sort()
    if any(a[1]>b[0] for a,b in zip(spans,spans[1:])):raise ValueError('Overlapping NCA sections')
    exefs=[];romfs=None
    for section,fs in sections:
        if fs[2:4]==b'\x01\x02':
            block,levels=struct.unpack_from('<II',fs,0x28)
            ho,hs,po,ps=struct.unpack_from('<4Q',fs,0x30)
            if levels!=2 or block<512 or block>1<<24 or block&(block-1) or not hs or not ps:
                raise ValueError('Unsupported NCA PFS0 hash geometry')
            hashes=section.sub(ho,hs);payload=section.sub(po,ps)
            if max(ho,po)<min(ho+hs,po+ps):raise ValueError('Overlapping NCA PFS0 layers')
            if hashes.digest()!=fs[8:40]:raise ValueError('NCA PFS0 master hash mismatch')
            check_blocks(section,hashes,po,ps,block)
            exefs.append(directory(payload,b'PFS0'))
        elif fs[2:4]==b'\x00\x03':
            magic,version,master_size,count=struct.unpack_from('<4sIII',fs,8)
            if magic!=b'IVFC' or version!=0x20000 or master_size!=32 or count!=7:
                raise ValueError('Unsupported NCA RomFS IVFC layout')
            layers=[];ranges=[]
            for i in range(6):
                offset,size,exponent,reserved=struct.unpack_from('<QQII',fs,24+24*i)
                if not size or not 9<=exponent<=24 or reserved:raise ValueError('Invalid NCA RomFS integrity layer')
                layer=section.sub(offset,size);layers.append((layer,1<<exponent));ranges.append((offset,offset+size))
            ranges.sort()
            if any(a[1]>b[0] for a,b in zip(ranges,ranges[1:])):raise ValueError('Overlapping NCA RomFS integrity layers')
            first,block=layers[0]
            if first.size>block or first.digest(padded=block)!=fs[0xc8:0xe8]:raise ValueError('NCA RomFS master hash mismatch')
            for i in range(1,6):
                child,block=layers[i];check_blocks(child,layers[i-1][0],0,child.size,block,True)
            if romfs is not None:raise ValueError('Multiple RomFS images require explicit module/asset linkage')
            romfs=layers[-1][0]
        else:raise ValueError('Unsupported NCA filesystem or patch layout')
    if len(exefs)!=1:raise ValueError('Expected exactly one Program ExeFS partition')
    return exefs[0],romfs


def executable(view):
    prefix=view.read(0,min(32,view.size))
    return prefix[:4]==b'NSO0' or prefix[16:20]==b'NRO0'


def choose(entries,program):
    if program is not None:
        if program not in entries:raise ValueError('Selected program member is not in the checked package directory')
        return program,entries[program]
    candidates=[];encrypted=[]
    for name,view in entries.items():
        if executable(view):candidates.append((name,view))
        elif name.casefold().endswith('.nca'):
            prefix=view.read(0,min(0x240,view.size))
            if prefix[0x200:0x204] in (b'NCA2',b'NCA3'):
                if prefix[0x205]==0:candidates.append((name,view))
            else:encrypted.append((name,view))
    if not candidates and len(encrypted)==1:return encrypted[0]
    if len(candidates)!=1:raise ValueError('Package contains no unique supported program; select a Program member with --program')
    return candidates[0]


def inventory(source):
    """Local member names/sizes for explicit selection, never entitlement data."""
    source=Path(source)
    with source.open('rb') as stream:
        def read(offset,size):stream.seek(offset);return stream.read(size)
        kind,items=members(View(read,source.stat().st_size))
        return dict(schema='porttool.switch-package-catalog/1',input_format=kind,
                    members=[dict(name=name,size=child.size) for name,child in items.items()],
                    executable_recovered=False,gameplay_tested=False)


def extracted_program(view,root,tool,keyset):
    if not tool or not keyset:raise ValueError('Encrypted NCA requires --nca-tool and --keyset pointing to existing local files')
    command=shutil.which(str(tool)) or str(Path(tool).resolve())
    if not Path(command).is_file() or not Path(keyset).is_file():raise ValueError('Configure an existing local extractor and local keyset')
    source=root/'private.nca';exefs=root/'exefs';romfs=root/'romfs.bin';exefs.mkdir()
    with source.open('wb') as stream:
        for p in range(0,view.size,1024*1024):stream.write(view.read(p,min(1024*1024,view.size-p)))
    # Tool output can contain keys. Never capture it in reports, chat or logs.
    try:
        result=subprocess.run([command,'-t','nca','-k',str(Path(keyset).resolve()),'--exefsdir='+str(exefs),
                               '--romfs='+str(romfs),str(source)],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=600)
    except subprocess.TimeoutExpired:raise ValueError('Local NCA extraction timed out; no extractor output was recorded') from None
    if result.returncode:raise ValueError('Configured local NCA extraction failed; extractor output was suppressed to keep credentials local')
    module=exefs/'main'
    if module.is_symlink() or not module.is_file() or module.stat().st_size>32*1024*1024:
        raise ValueError('Local extraction did not produce a bounded main executable')
    if romfs.is_symlink() or romfs.exists() and (not romfs.is_file() or romfs.stat().st_size>MAX_IMAGE):
        raise ValueError('Local extraction produced an invalid or oversized RomFS image')
    return module,romfs.read_bytes() if romfs.is_file() else None


def recover_package(source,symbols,output,entries=(),*,program=None,nca_tool=None,keyset=None):
    from .switch_arm64 import recover
    source=Path(source)
    with source.open('rb') as stream,tempfile.TemporaryDirectory(prefix='porttool-package-') as temporary:
        root=Path(temporary);before=os.fstat(stream.fileno())
        def read(offset,size):stream.seek(offset);return stream.read(size)
        view=View(read,before.st_size);kind,items=members(view);name,selected=choose(items,program)
        package_hash=view.digest().hex();romfs=None;method='plaintext filesystem with content hashes';module=root/'main'
        if executable(selected):
            if selected.size>32*1024*1024:raise ValueError('Selected executable exceeds the supported image budget')
            module.write_bytes(selected.read(0,selected.size));method='direct homebrew executable member'
        else:
            prefix=selected.read(0,min(selected.size,0xc00))
            encrypted=prefix[0x200:0x204] not in (b'NCA2',b'NCA3')
            if not encrypted and len(prefix)==0xc00:
                encrypted=any(struct.unpack_from('<I',prefix,0x240+16*i)[0] and prefix[0x404+512*i]!=1 for i in range(4))
            if encrypted:
                module,romfs=extracted_program(selected,root,nca_tool,keyset);method='explicitly configured local extractor with keys omitted'
            else:
                files,assets=nca_filesystems(selected)
                possible=[(n,v) for n,v in files.items() if executable(v)]
                selected_main=next(((n,v) for n,v in possible if n=='main'),None)
                if selected_main is None:
                    if len(possible)!=1:raise ValueError('ExeFS has no unique supported main executable')
                    selected_main=possible[0]
                main_name,main=selected_main
                if main.size>32*1024*1024:raise ValueError('ExeFS executable exceeds the supported image budget')
                module.write_bytes(main.read(0,main.size))
                if assets is not None:
                    if assets.size>MAX_IMAGE:raise ValueError('RomFS exceeds this static embedding budget')
                    romfs=assets.read(0,assets.size)
        after=os.fstat(stream.fileno())
        if (before.st_size,before.st_mtime_ns)!=(after.st_size,after.st_mtime_ns):raise ValueError('Package changed during local recovery')
        report=recover(module,symbols,output,entries,romfs=romfs)
        report['module_sha256']=report['input_sha256'];report['input_sha256']=package_hash;report['input_format']=kind
        report['package']=dict(program_member=name,method=method,signature_authenticated=False,
                               other_modules_linked=False,retail_compatibility=False,keys_exported=False)
        if output is not None:(Path(output)/'recovery.local.json').write_text(json.dumps(report,indent=2)+'\n')
        return report

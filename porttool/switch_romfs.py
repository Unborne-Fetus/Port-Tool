"""Checked, local Switch RomFS trees and immutable host file tables."""
import hashlib
import struct

MAX_IMAGE=256*1024*1024
MAX_FILES=4096
MAX_DIRECTORIES=1024
NONE=0xffffffff


def read_romfs(data):
    if not isinstance(data,bytes) or not 80<=len(data)<=MAX_IMAGE:
        raise ValueError('Expected a bounded complete RomFS image')
    h=struct.unpack_from('<10Q',data)
    if h[0]!=80 or not 80<=h[9]<=len(data):raise ValueError('Invalid RomFS header or file-data offset')
    spans=[]
    for offset,size in zip(h[1:9:2],h[2:9:2]):
        if offset<80 or offset%4 or size%4 or offset+size>h[9]:raise ValueError('RomFS table leaves metadata region')
        if size:spans.append((offset,offset+size))
    spans.sort()
    if any(a[1]>b[0] for a,b in zip(spans,spans[1:])):raise ValueError('Overlapping RomFS metadata tables')
    def table(offset,size,files):
        entries={};cursor=0;fixed=32 if files else 24;limit=MAX_FILES if files else MAX_DIRECTORIES
        while cursor<size:
            if size-cursor<fixed:raise ValueError('Truncated RomFS metadata entry')
            p=offset+cursor
            if files:
                parent,sibling,start,length,hashed,n=struct.unpack_from('<IIQQII',data,p)
                values=dict(parent=parent,sibling=sibling,start=start,length=length,hashed=hashed)
            else:
                parent,sibling,directory,file,hashed,n=struct.unpack_from('<6I',data,p)
                values=dict(parent=parent,sibling=sibling,directory=directory,file=file,hashed=hashed)
            padded=(fixed+n+3)&~3
            if n>255 or cursor+padded>size:raise ValueError('Invalid RomFS metadata name length')
            name=data[p+fixed:p+fixed+n].decode('utf-8','strict')
            if (not name and (files or cursor!=0) or name in ('.','..') or
                    any(ord(c)<32 or ord(c)==127 or c in '/\\:\0' for c in name)):
                raise ValueError('Unsafe RomFS path component')
            if any(data[p+fixed+n:p+padded]):raise ValueError('Nonzero RomFS name padding')
            entries[cursor]=dict(values,name=name)
            if len(entries)>limit:raise ValueError('RomFS metadata entry budget exceeded')
            cursor+=padded
        return entries
    directories=table(h[3],h[4],False);files=table(h[7],h[8],True)
    if 0 not in directories or directories[0]['name'] or directories[0]['parent'] not in (0,NONE) or directories[0]['sibling']!=NONE:
        raise ValueError('Invalid RomFS root directory')
    for offset,size,entries in ((h[1],h[2],directories),(h[5],h[6],files)):
        for (index,) in struct.iter_unpack('<I',data[offset:offset+size]):
            if index!=NONE and index not in entries:raise ValueError('Invalid RomFS hash bucket')
        for item in entries.values():
            if item['hashed']!=NONE and item['hashed'] not in entries:raise ValueError('Invalid RomFS hash chain')
    seen_dirs,seen_files=set(),set();pending=[(0,'')];result=[];data_spans=[]
    while pending:
        index,path=pending.pop()
        if index in seen_dirs or index not in directories:raise ValueError('Cyclic or invalid RomFS directory tree')
        seen_dirs.add(index);node=directories[index];names=set()
        for kind,entries,seen in (('directory',directories,seen_dirs),('file',files,seen_files)):
            child=node[kind];siblings=set()
            while child!=NONE:
                if child in siblings or child not in entries:raise ValueError('Cyclic or invalid RomFS sibling chain')
                siblings.add(child);item=entries[child]
                if item['parent']!=index or item['name'] in names:raise ValueError('Invalid RomFS parent or duplicate path')
                names.add(item['name']);full=path+'/'+item['name'] if path else item['name']
                if len(full.encode('utf-8'))>1024:raise ValueError('RomFS path exceeds local runtime limit')
                if kind=='directory':pending.append((child,full))
                else:
                    if child in seen:raise ValueError('RomFS file appears in multiple directories')
                    seen.add(child);start=h[9]+item['start'];end=start+item['length']
                    if end>len(data):raise ValueError('RomFS file data exceeds image')
                    if item['length']:data_spans.append((start,end))
                    result.append(dict(path=full,data=data[start:end]))
                child=item['sibling']
    if seen_dirs!=set(directories) or seen_files!=set(files):raise ValueError('Unreferenced RomFS metadata entries')
    data_spans.sort()
    if any(a[1]>b[0] for a,b in zip(data_spans,data_spans[1:])):raise ValueError('Overlapping RomFS file data')
    return sorted(result,key=lambda item:item['path'])


def nro_romfs(tail):
    if len(tail)<56 or tail[:8]!=b'ASET\0\0\0\0':raise ValueError('Invalid NRO ASET header')
    spans=[];romfs=None
    for i in range(3):
        offset,size=struct.unpack_from('<QQ',tail,8+16*i)
        if not size:continue
        if offset<56 or offset+size>len(tail):raise ValueError('NRO asset leaves ASET region')
        spans.append((offset,offset+size))
        if i==2:romfs=tail[offset:offset+size]
    spans.sort()
    if any(a[1]>b[0] for a,b in zip(spans,spans[1:])):raise ValueError('Overlapping NRO assets')
    if romfs is not None:read_romfs(romfs)
    return romfs


def emit_assets(data,generate=True):
    files=read_romfs(data) if data is not None else []
    report=dict(present=data is not None,files=len(files),bytes=sum(len(item['data']) for item in files),
                sha256=hashlib.sha256(data).hexdigest() if data is not None else None)
    if not generate:return '',report
    blob=b''.join(f['data'] for f in files);offset=0;rows=[]
    for item in files:
        # Octal bytes produce identical UTF-8 paths under all C execution
        # character sets and cannot introduce source code or string escapes.
        name='"'+''.join('\\%03o'%b for b in item['path'].encode('utf-8'))+'"'
        rows.append('{'+f'{name},{offset}u,{len(item["data"])}u'+'}')
        offset+=len(item['data'])
    source=['/* PORTTOOL_PRIVATE_GAME_DATA: embedded local RomFS; do not exchange. */',
            'typedef struct {const char*name;size_t offset,size;} A64RomFile;',
            f'#define A64_ROMFS_PRESENT {int(data is not None)}',f'#define A64_ROMFS_FILES {len(files)}u',
            f'static const unsigned char a64_romfs_blob[{max(1,len(blob))}]={{']
    source+= [','.join(map(str,blob[p:p+32]))+',' for p in range(0,len(blob),32)] or ['0']
    source+=['};',f'static const A64RomFile a64_romfs_files[{max(1,len(files))}]={{',','.join(rows) or '{0,0,0}','};']
    return '\n'.join(source)+'\n',report

"""Original small RomFS images for local filesystem and package tests."""
import struct


def pack_romfs(files):
    paths=sorted(files);directories={''}
    for path in paths:
        parts=path.split('/')
        directories.update('/'.join(parts[:i]) for i in range(1,len(parts)))
    directories=sorted(directories)
    dpos={};size=0
    for path in directories:dpos[path]=size;size+=(24+len(path.split('/')[-1].encode())+3)&~3
    fpos={};size=0
    for path in paths:fpos[path]=size;size+=(32+len(path.split('/')[-1].encode())+3)&~3
    directory_table=bytearray();file_table=bytearray();contents=bytearray();none=0xffffffff
    def parent(path):return path.rsplit('/',1)[0] if '/' in path else ''
    def sibling(path,values):
        group=[p for p in values if p!=path and parent(p)==parent(path) and p>path]
        return min(group) if group else None
    def metadata(row,name):
        value=row+name.encode();return value+bytes((-len(value))%4)
    for i,path in enumerate(directories):
        children=[p for p in directories if p and parent(p)==path];childfiles=[p for p in paths if parent(p)==path]
        nextdir=sibling(path,[p for p in directories if p]) if path else None
        row=struct.pack('<6I',dpos[parent(path)],dpos[nextdir] if nextdir else none,
                        dpos[min(children)] if children else none,fpos[min(childfiles)] if childfiles else none,
                        dpos[directories[i+1]] if i+1<len(directories) else none,len(path.split('/')[-1].encode()))
        directory_table.extend(metadata(row,path.split('/')[-1]))
    for i,path in enumerate(paths):
        contents.extend(bytes((-len(contents))%16));offset=len(contents);contents.extend(files[path])
        nextfile=sibling(path,paths);name=path.split('/')[-1]
        row=struct.pack('<IIQQII',dpos[parent(path)],fpos[nextfile] if nextfile else none,offset,len(files[path]),
                        fpos[paths[i+1]] if i+1<len(paths) else none,len(name.encode()))
        file_table.extend(metadata(row,name))
    dhash=80;dmeta=dhash+4;fhash=dmeta+len(directory_table);fmeta=fhash+4;data=(fmeta+len(file_table)+15)&~15
    header=struct.pack('<10Q',80,dhash,4,dmeta,len(directory_table),fhash,4,fmeta,len(file_table),data)
    value=header+struct.pack('<I',0)+directory_table+struct.pack('<I',0 if paths else none)+file_table
    return value+bytes(data-len(value))+contents

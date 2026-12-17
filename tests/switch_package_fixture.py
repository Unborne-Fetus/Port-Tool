"""Unsigned plaintext container fixtures. No Nintendo keys or signatures."""
import hashlib
import struct


def directory(files,magic=b'PFS0'):
    names=bytearray();rows=bytearray();body=bytearray()
    for name,data in files:
        rows.extend(struct.pack('<QQII',len(body),len(data),len(names),min(512,len(data)) if magic==b'HFS0' else 0))
        if magic==b'HFS0':rows.extend(bytes(8)+hashlib.sha256(data[:512]).digest())
        names.extend(name.encode()+b'\0');body.extend(data)
    header=struct.pack('<4sIII',magic,len(files),len(names),0)+rows+names
    return bytes(header+body),len(header)


def program_nca(module,romfs=None):
    # Minimal unsigned META/ACI0/ACID with bounded empty access lists. This
    # is sufficient for local tooling, not a Nintendo-signed installation.
    npdm=bytearray(0x400);npdm[:4]=b'META';npdm[12]=7;npdm[14]=0x2c
    struct.pack_into('<I',npdm,0x1c,0x40000);npdm[0x20:0x2e]=b'Port Tool test'
    struct.pack_into('<4I',npdm,0x70,0x80,0x80,0x100,0x300)
    npdm[0x80:0x84]=b'ACI0';struct.pack_into('<6I',npdm,0xa0,0x40,0x20,0x60,0,0x60,0)
    npdm[0x300:0x304]=b'ACID';struct.pack_into('<I',npdm,0x304,0x200)
    struct.pack_into('<6I',npdm,0x320,0x240,0x20,0x260,0,0x260,0)
    pfs,_=directory([('main',module),('main.npdm',bytes(npdm))])
    hashes=b''.join(hashlib.sha256(pfs[p:p+4096]).digest() for p in range(0,len(pfs),4096))
    offset=(len(hashes)+511)&~511
    section=hashes+bytes(offset-len(hashes))+pfs
    fs=bytearray(512);struct.pack_into('<H',fs,0,2);fs[2:5]=bytes([1,2,1]);fs[8:40]=hashlib.sha256(hashes).digest()
    struct.pack_into('<II4Q',fs,40,4096,2,0,len(hashes),offset,len(pfs))
    sections=[(bytes(fs),section)]
    if romfs is not None:
        levels=[romfs]
        for _ in range(5):
            lower=levels[-1]
            levels.append(b''.join(hashlib.sha256(lower[p:p+4096]+bytes(4096-len(lower[p:p+4096]))).digest() for p in range(0,len(lower),4096)))
        levels.reverse();blob=bytearray();fs=bytearray(512);struct.pack_into('<H',fs,0,2);fs[2:5]=bytes([0,3,1])
        struct.pack_into('<4sIII',fs,8,b'IVFC',0x20000,32,7)
        for i,level in enumerate(levels):
            blob.extend(bytes((-len(blob))%4096));offset=len(blob);blob.extend(level)
            struct.pack_into('<QQII',fs,24+24*i,offset,len(level),12,0)
        fs[0xc8:0xe8]=hashlib.sha256(levels[0]+bytes(4096-len(levels[0]))).digest()
        sections.append((bytes(fs),bytes(blob)))
    header=bytearray(0xc00);header[0x200:0x204]=b'NCA3';header[0x205]=0;body=bytearray()
    for i,(fs,section) in enumerate(sections):
        start=(len(header)+len(body))//512;section+=bytes((-len(section))%512);body.extend(section)
        struct.pack_into('<II',header,0x240+i*16,start,start+len(section)//512)
        header[0x400+512*i:0x600+512*i]=fs;header[0x280+32*i:0x2a0+32*i]=hashlib.sha256(fs).digest()
    struct.pack_into('<Q',header,0x208,len(header)+len(body))
    return bytes(header+body)


def package(module,kind,romfs=None,keyset=None):
    nca=program_nca(module,romfs)
    if keyset is not None:nca=encrypt_fixture_nca(nca,keyset)
    if kind=='nsp':return directory([('program.nca',nca)])[0]
    secure,_=directory([('program.nca',nca)],b'HFS0')
    root,size=directory([('secure',secure)],b'HFS0')
    header=bytearray(512);header[0x100:0x104]=b'HEAD';struct.pack_into('<QQ',header,0x130,512,size)
    header[0x140:0x160]=hashlib.sha256(root[:size]).digest()
    return bytes(header+root)


def encrypt_fixture_nca(raw,keyset):
    """Use fresh test-only keys for real AES-XTS header/AES-CTR section tests."""
    from cryptography.hazmat.primitives.ciphers import Cipher,algorithms,modes
    from pathlib import Path
    import secrets
    header_key=secrets.token_bytes(32);area_key=secrets.token_bytes(16);content_keys=secrets.token_bytes(64)
    data=bytearray(raw)
    for i in range(4):
        start,end=struct.unpack_from('<II',data,0x240+16*i)
        if not start:continue
        header=0x400+512*i;data[header+4]=3
        data[0x280+32*i:0x2a0+32*i]=hashlib.sha256(data[header:header+512]).digest()
        offset=start*512;counter=bytes(data[header+0x140:header+0x148])[::-1]+(offset//16).to_bytes(8,'big')
        cipher=Cipher(algorithms.AES(content_keys[32:48]),modes.CTR(counter)).encryptor()
        data[offset:end*512]=cipher.update(bytes(data[offset:end*512]))+cipher.finalize()
    cipher=Cipher(algorithms.AES(area_key),modes.ECB()).encryptor()
    data[0x300:0x340]=cipher.update(content_keys)+cipher.finalize()
    for sector in range(6):
        cipher=Cipher(algorithms.AES(header_key),modes.XTS(sector.to_bytes(16,'big'))).encryptor()
        data[512*sector:512*(sector+1)]=cipher.update(bytes(data[512*sector:512*(sector+1)]))+cipher.finalize()
    Path(keyset).write_text('header_key = '+header_key.hex()+'\nkey_area_key_application_00 = '+area_key.hex()+'\n')
    try:Path(keyset).chmod(0o600)
    except OSError:pass
    return bytes(data)

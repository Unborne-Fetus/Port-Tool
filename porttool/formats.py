"""Bounded, read-only executable/container parsers. No game-name database."""
from __future__ import annotations
from dataclasses import dataclass, field, asdict
from pathlib import Path, PurePosixPath
import hashlib
import struct
import zipfile
import stat
from . import sevenzip


class FormatError(ValueError):
    pass


@dataclass
class Segment:
    name: str
    address: int
    offset: int
    size: int
    memory_size: int
    executable: bool = False
    confidence: str = "container"


@dataclass
class Image:
    format: str
    architecture: str
    platform: str
    endian: str
    entry: int | None = None
    segments: list[Segment] = field(default_factory=list)
    symbols: list[dict] = field(default_factory=list)
    assets: list[dict] = field(default_factory=list)
    metadata: dict = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)

    def to_dict(self):
        return asdict(self)


class Reader:
    def __init__(self, path: Path):
        self.path = Path(path)
        self.size = self.path.stat().st_size
        self.file = self.path.open("rb")

    def read(self, offset, size):
        if offset < 0 or size < 0 or offset + size > self.size:
            raise FormatError(f"File range outside the input: {offset:#x}+{size:#x}")
        self.file.seek(offset)
        data = self.file.read(size)
        if len(data) != size:
            raise FormatError("Input changed or ended while being read")
        return data

    def close(self):
        self.file.close()


def sha256(path):
    h = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for part in iter(lambda: stream.read(1024 * 1024), b""):
            h.update(part)
    return h.hexdigest()


def canonical_n64(data, order):
    data = bytearray(data)
    if order == "v64":
        if len(data) % 2: raise FormatError("Byte-swapped ROM has an odd length")
        data[0::2], data[1::2] = data[1::2], data[0::2]
    elif order == "n64":
        if len(data) % 4: raise FormatError("Word-swapped ROM is not word aligned")
        data[0::4],data[3::4]=data[3::4],data[0::4]
        data[1::4],data[2::4]=data[2::4],data[1::4]
    return bytes(data)


def read_segment(path, segment, size, order=None):
    with Path(path).open("rb") as f:
        f.seek(segment.offset)
        data = f.read(min(segment.size, size))
    if order:
        data = canonical_n64(data[:len(data) & ~3], order)
    return data


def _dol(r, base=0):
    header = r.read(base, 0x100)
    words = struct.unpack(">64I", header)
    segments = []
    for i in range(18):
        offset, address, size = words[i], words[18+i], words[36+i]
        if not size: continue
        if offset < 0x100 or not (0x80000000 <= address < 0x94000000):
            raise FormatError("DOL has an invalid section offset or load address")
        if address + size > 0x94000000 or base + offset + size > r.size:
            raise FormatError("DOL section extends outside memory or the file")
        segments.append(Segment(f"text{i}" if i < 7 else f"data{i-7}", address,
                                base+offset, size, size, i < 7))
    entry = words[56]
    if not segments or not any(s.executable and s.address <= entry < s.address+s.size for s in segments):
        raise FormatError("DOL entry point is not inside a text section")
    for i, left in enumerate(segments):
        for right in segments[i+1:]:
            if max(left.address, right.address) < min(left.address+left.size, right.address+right.size):
                raise FormatError("DOL load sections overlap")
    bss, size = words[54], words[55]
    if size:
        if bss < 0x80000000 or bss + size > 0x94000000:
            raise FormatError("DOL BSS is outside supported PowerPC memory")
        segments.append(Segment("bss", bss, 0, 0, size))
    return Image("dol", "powerpc32", "gamecube/wii", "big", entry, segments,
                 metadata={"dol_offset": base})


def _elf(r):
    ident = r.read(0, 16)
    if ident[4] not in (1, 2) or ident[5] not in (1, 2):
        raise FormatError("Unsupported ELF class or byte order")
    bits, endian = (32 if ident[4] == 1 else 64), ("<" if ident[5] == 1 else ">")
    fmt = endian + ("HHIIIIIHHHHHH" if bits == 32 else "HHIQQQIHHHHHH")
    h = struct.unpack(fmt, r.read(16, struct.calcsize(fmt)))
    typ, machine, _, entry, phoff, shoff, flags, _, phsize, phnum, shsize, shnum, stridx = h
    if phnum > 4096 or shnum > 16384: raise FormatError("ELF table is unreasonably large")
    arches = {3:"x86",8:"mips",20:"powerpc32",21:"powerpc64",40:"arm",62:"x86_64",183:"aarch64",243:"riscv"}
    image = Image(f"elf{bits}", arches.get(machine, f"elf-machine-{machine}"), "executable", "little" if endian == "<" else "big", entry,
                  metadata={"machine": machine, "bits": bits, "elf_type":typ, "elf_flags":flags})
    pfmt = endian + ("IIIIIIII" if bits == 32 else "IIQQQQQQ")
    if phnum and phsize < struct.calcsize(pfmt): raise FormatError("Truncated ELF program-header entries")
    r.read(phoff, phsize * phnum)
    for i in range(phnum):
        p = struct.unpack(pfmt, r.read(phoff+i*phsize, struct.calcsize(pfmt)))
        if bits == 32: ptype, off, va, _, filesz, memsz, fl, _ = p
        else: ptype, fl, off, va, _, filesz, memsz, _ = p
        if ptype != 1: continue
        if filesz > memsz or off + filesz > r.size: raise FormatError("Invalid ELF load segment")
        image.segments.append(Segment(f"load{i}", va, off, filesz, memsz, bool(fl & 1)))
    sfmt = endian + ("IIIIIIIIII" if bits == 32 else "IIQQQQIIQQ")
    sections=[]
    if shnum and shsize < struct.calcsize(sfmt): raise FormatError("Truncated ELF section-header entries")
    r.read(shoff, shsize * shnum)
    for i in range(shnum):
        s = struct.unpack(sfmt, r.read(shoff+i*shsize, struct.calcsize(sfmt)))
        if s[1] != 8 and s[4]+s[5] > r.size: raise FormatError("ELF section is outside input")
        sections.append(s)
    names=b""
    if stridx < len(sections):
        n=sections[stridx]
        if n[5] <= 8*1024*1024: names=r.read(n[4], n[5])
    def string(table, offset):
        if offset >= len(table): return ""
        end=table.find(b"\0",offset,min(len(table),offset+256))
        return table[offset:end if end>=0 else offset+256].decode("utf-8", "replace")
    if not image.segments:
        for i,s in enumerate(sections):
            if s[2] & 2 and s[5]:
                image.segments.append(Segment(string(names,s[0]) or f"section{i}",s[3],s[4],0 if s[1]==8 else s[5],s[5],bool(s[2]&4)))
    for s in sections:
        if s[1] not in (2,11) or not s[9] or s[6]>=len(sections): continue
        table=sections[s[6]]
        if table[5]>8*1024*1024: continue
        strings=r.read(table[4],table[5]); count=min(s[5]//s[9],100000)
        symfmt=endian+("IIIBBH" if bits==32 else "IBBHQQ")
        if s[9]<struct.calcsize(symfmt): raise FormatError("Invalid ELF symbol size")
        for i in range(count):
            v=struct.unpack(symfmt,r.read(s[4]+i*s[9],struct.calcsize(symfmt)))
            if bits==32: name,addr,size,info,_,idx=v
            else: name,info,_,idx,addr,size=v
            if info & 15 == 2 and idx and addr:
                image.symbols.append({"name":string(strings,name) or f"func_{addr:x}","address":addr,"size":size,"confidence":"symbol"})
                if len(image.symbols)>=10000: break
    return image


def _pe(r):
    pe=struct.unpack("<I",r.read(0x3c,4))[0]
    if r.read(pe,4)!=b"PE\0\0": raise FormatError("MZ input has no PE signature")
    machine, nsec, _, _, _, nopt, _=struct.unpack("<HHIIIHH",r.read(pe+4,20))
    if nsec>4096 or nopt<64: raise FormatError("Invalid PE section or optional header size")
    opt=r.read(pe+24,nopt); magic=struct.unpack_from("<H",opt)[0]
    if magic not in (0x10b,0x20b): raise FormatError("Unsupported PE optional header")
    bits=32 if magic==0x10b else 64
    base=struct.unpack_from("<I" if bits==32 else "<Q",opt,28 if bits==32 else 24)[0]
    entry=base+struct.unpack_from("<I",opt,16)[0]
    image=Image(f"pe{bits}",{0x14c:"x86",0x8664:"x86_64",0xaa64:"aarch64",0x1c4:"arm"}.get(machine,f"pe-machine-{machine}"),"windows","little",entry,
                metadata={"machine":machine,"bits":bits,"image_base":base})
    for i in range(nsec):
        s=r.read(pe+24+nopt+i*40,40)
        name=s[:8].split(b"\0")[0].decode("ascii","replace")
        vsize,va,size,off=struct.unpack_from("<IIII",s,8); fl=struct.unpack_from("<I",s,36)[0]
        if size and off+size>r.size: raise FormatError("PE section exceeds input")
        image.segments.append(Segment(name,base+va,off,size,max(size,vsize),bool(fl&0x20000000)))
    image.warnings.append("PE machine type identifies the host executable; a bundled retro game may use a different CPU.")
    return image


def _disc(r):
    h=r.read(0,0x440); dol,fst,size=struct.unpack_from(">III",h,0x420)
    image=_dol(r,dol); image.format="gamecube-disc";image.platform="gamecube"
    image.metadata.update({"disc_id":h[:6].decode("ascii","replace"),"title":h[0x20:0x400].split(b"\0")[0].decode("utf-8","replace")[:200],"fst_offset":fst,"fst_size":size})
    if size>16*1024*1024 or size<12: raise FormatError("Invalid disc file table size")
    table=r.read(fst,size); count=struct.unpack_from(">I",table,8)[0]
    if count<1 or count*12>size or count>200000: raise FormatError("Invalid disc file table count")
    strings=table[count*12:]; stack=[("",count)]
    for i in range(1,count):
        while stack and i>=stack[-1][1]: stack.pop()
        if not stack: raise FormatError("Invalid disc directory nesting")
        word,off,length=struct.unpack_from(">III",table,i*12); noff=word&0xffffff
        if noff>=len(strings): raise FormatError("Invalid disc filename offset")
        name=strings[noff:].split(b"\0",1)[0].decode("utf-8","replace")
        if not name or "/" in name or "\\" in name or name in (".",".."): raise FormatError("Unsafe disc filename")
        path=stack[-1][0]+name
        if word>>24:
            if length<=i or length>stack[-1][1]: raise FormatError("Invalid disc directory range")
            stack.append((path+"/",length))
        else:
            if off+length>r.size: raise FormatError("Disc asset exceeds image")
            image.assets.append({"path":path,"offset":off,"size":length})
    return image


def safe_member(name):
    path=PurePosixPath(name)
    if path.is_absolute() or not path.parts or any(p in ("..", ".") for p in path.parts) or "\\" in name or ":" in name:
        raise FormatError("Archive path is not safe to extract")
    return path


def _genesis(r, h):
    console = h[0x100:0x110].decode("ascii","replace").strip(" \0")
    sp, entry = struct.unpack_from(">II",h,0)
    rom_start, rom_end = struct.unpack_from(">II",h,0x1a0)
    if r.size & 1 or entry < 0x200 or entry & 1 or entry + 2 > r.size or entry > 0xffffff:
        raise FormatError("Genesis cartridge has an invalid or truncated 68000 reset vector")
    # The reset vector can be clear, e.g. the startup code sets A7 itself.
    # Do not label the entire data region executable: only sample from entry.
    span = min(r.size-entry,0x100000)
    def field(lo,hi):
        return h[lo:hi].decode("ascii","replace").strip(" \0")
    title = field(0x150,0x180) or field(0x120,0x150)
    warnings = ["Reset vectors and bounded 68000 sampling do not establish executable coverage. "
                "Code, data, dynamic dispatch targets and the separate Z80 program need review."]
    if rom_start != 0 or rom_end + 1 != r.size:
        warnings.append("Header ROM span differs from the file size; review mapper, padding or dump layout.")
    if console.upper().startswith("SEGA SSF"):
        warnings.append("This header advertises a banked cartridge; the flat reset sample does not map switched banks.")
    return Image("genesis-rom","m68k","genesis","big",entry,
        [Segment("68000 reset sample",entry,entry,span,span,True,"raw cartridge; not code bounds")],
        metadata={"console":console,"title":title,"product_code":field(0x180,0x18e),
          "region":field(0x1f0,0x200),"initial_stack":sp,"rom_start":rom_start,"rom_end":rom_end,
          "header_checksum":struct.unpack_from(">H",h,0x18e)[0]},
        warnings=warnings)


def _gba(r, h):
    """Recognize a standard GBA Game Pak without trusting its filename."""
    reset = int.from_bytes(h[:4], "little")
    if (h[0xb2] != 0x96 or h[4:12] != bytes.fromhex("24ffae51699aa221")
            or reset >> 24 != 0xea):
        return None
    if r.size > 32 * 1024 * 1024:
        raise FormatError("GBA image exceeds the standard 32 MiB cartridge window")
    if (sum(h[0xa0:0xbe]) + 0x19) & 0xff:
        raise FormatError("Invalid GBA cartridge header checksum")
    displacement = reset & 0xffffff
    if displacement & 0x800000:
        displacement -= 0x1000000
    target = 8 + displacement * 4
    if not 0xc0 <= target <= r.size - 4:
        raise FormatError("GBA ARM reset branch points outside cartridge program bytes")
    base = 0x08000000
    return Image("gba-rom", "arm", "gba", "little", base,
                 [Segment("ARM reset vector", base, 0, 4, 4, True, "verified header"),
                  Segment("cartridge program/data", base+0xc0, 0xc0, r.size-0xc0,
                          r.size-0xc0, False, "unclassified cartridge bytes")],
                 metadata={"cpu": "ARM7TDMI", "initial_mode": "ARM",
                           "reset_target": base+target, "bits": 32,
                           "title": h[0xa0:0xac].decode("ascii", "replace").rstrip("\0 "),
                           "game_code": h[0xac:0xb0].decode("ascii", "replace")},
                 warnings=["Only the ARM reset vector is verified executable. Recover ARM/Thumb regions and RAM-loaded code before static translation."])


def probe(path):
    r=Reader(Path(path))
    try:
        from .switch_container import LIMIT, probe_switch_container
        prefix = r.read(0, min(4, r.size))
        if prefix == b"NSO0":
            from .switch_arm64 import _read, MEMORY
            from .switch_nso import read_nso
            try:
                n = read_nso(_read(path), MEMORY // 2)
            except ValueError as error:
                raise FormatError(str(error)) from error
            return Image("switch-nso", "aarch64", "switch", "little",
                segments=[Segment(s["name"], s["address"], s["offset"], s["stored_size"],
                                  s["size"] + (n["bss"] if s["name"] == "data" else 0),
                                  s["name"] == "text", "lz4-block" if s["compressed"] else "container") for s in n["segments"]],
                metadata={"bss_size": n["bss"], "flags": n["flags"]},
                warnings=["Standalone NSO0 only; requires the exact matching ELF with symbols."])
        try:
            if prefix == b"PFS0":
                container = probe_switch_container(r.read, r.size, prefix)
            elif r.size >= 0x104 and r.read(0x100, 4) == b"HEAD":
                container = probe_switch_container(r.read, r.size, r.read(0, min(0x140, r.size)))
            else:
                container = None
        except ValueError as error:
            raise FormatError(str(error)) from error
        if container:
            kind, inventory = container
            return Image(kind, "unknown", "switch", "little", metadata=inventory, warnings=[LIMIT])
        h=r.read(0,min(0x440,r.size))
        if len(h)>=0x80 and h[0x10:0x14]==b"NRO0":
            from .switch_arm64 import read_nro
            n=read_nro(path)
            return Image("switch-nro","aarch64","switch","little",0,
                [Segment(s["name"],s["address"],s["offset"],s["size"],s["size"],s["name"]=="text") for s in n["segments"]],
                metadata={"bss_size":n["bss"],"asset_tail":n["asset_tail"]},
                warnings=["Static recovery needs the matching symbol-bearing ELF; NRO detection alone does not establish recoverability or gameplay."])
        from .retro import probe_cartridge, probe_optical
        from .sony_retro import probe_sony_executable
        sony_hint = h.startswith((b"PS-X EXE", b"~PSP", b"\x00PBP"))
        if h.startswith(b"\x7fELF") and len(h) >= 52 and h[4:7] == b"\x01\x01\x01":
            sony_hint = h[18:20] == b"\x08\x00" and (
                h[16:18] == b"\xa0\xff" or h[38] in (0x92, 0xa2)
                or (r.path.suffix.lower() in (".prx", ".pbp") and h[39] & 0xf0 == 0x20))
        if sony_hint:
            if r.size > 64 * 1024 * 1024 and not h.startswith(b"~PSP"):
                raise FormatError("Sony executable exceeds the bounded 64 MiB inspection limit")
            sony = probe_sony_executable(h if h.startswith(b"~PSP") else r.read(0, r.size), r.path.suffix)
            if sony:
                fmt, arch, platform = sony["format"], sony.get("architecture", "mips-allegrex"), sony["platform"]
                entry = sony.get("entry") if sony["valid"] else None
                segments = []
                if sony["valid"] and fmt == "ps-x-exe":
                    segments = [Segment("PS-X EXE text", sony["load_address"], 2048, sony["load_size"],
                                        sony["load_size"], True, "bounded load mapping")]
                elif sony["valid"] and fmt == "elf32":
                    segments = _elf(r).segments
                return Image(f"{platform}-elf" if fmt == "elf32" else fmt, arch, platform, "little",
                             entry, segments, metadata=sony,
                             warnings=[sony.get("reason", "Executable identity and load mapping do not prove playable support.")])
        if h.startswith(b"\x7fELF"): return _elf(r)
        if h.startswith(b"MZ"): return _pe(r)
        from .nds import probe_nds
        ds=probe_nds(r,h)
        if ds is not None:return ds
        if len(h)>=0xc0:
            gba=_gba(r,h)
            if gba is not None: return gba
        orders={b"\x80\x37\x12\x40":"z64",b"\x37\x80\x40\x12":"v64",b"\x40\x12\x37\x80":"n64"}
        if h[:4] in orders:
            if r.size<0x1000 or r.size%4: raise FormatError("Truncated or unaligned N64 ROM")
            order=orders[h[:4]]; h=canonical_n64(h[:len(h)&~3],order);entry=struct.unpack_from(">I",h,8)[0]
            return Image("n64-rom","mips64","n64","big",entry,
                [Segment("boot-load candidate",entry,0x1000,min(r.size-0x1000,0x100000),min(r.size-0x1000,0x100000),True,"unverified boot mapping")],
                metadata={"byte_order":order,"title":h[0x20:0x34].decode("ascii","replace").strip(),"cartridge_id":h[0x3b:0x3f].decode("ascii","replace")},
                warnings=["The ROM header does not prove code/function boundaries or the complete boot memory map. Overlays and compressed code need recovery."])
        # Archive and well-known formats take priority over optional cartridge signatures.
        if len(h)>=0x200:
            console=h[0x100:0x110].rstrip(b" \0").upper()
            if console==b"SEGA" or console.startswith((b"SEGA GENESIS",b"SEGA MEGA DRIVE",b"SEGA MEGADRIVE",b"SEGA SSF")):
                return _genesis(r,h)
        if len(h)>=0x440 and h[0x1c:0x20]==b"\xc2\x33\x9f\x3d": return _disc(r)
        if h.startswith(b"RVZ\x01"): return Image("rvz","powerpc32","gamecube/wii","big",warnings=["Decompress the container with nodtool or DolphinTool before code recovery."])
        if h.startswith(sevenzip.MAGIC):
            assets, hints = sevenzip.inventory(path)
            return Image("7z","unknown","archive","unknown",assets=assets,
                warnings=hints+["Choose a ROM or executable member; archive contents are not executed."])
        if h.startswith(b"PK\x03\x04"):
            with zipfile.ZipFile(path) as z:
                members=z.infolist()
                if len(members)>200000: raise FormatError("Archive contains too many members")
                assets=[{"path":m.filename,"size":m.file_size,"compressed_size":m.compress_size} for m in members[:20000] if not m.is_dir()]
            return Image("zip","unknown","archive","unknown",assets=assets,warnings=["Choose an executable or disc image inside this archive; archive contents are not executed."])
        retro = probe_cartridge(r, h) or probe_optical(r, h)
        if retro is not None:
            return retro
        if len(h)>=0x100:
            try: return _dol(r)
            except FormatError: pass
        from .snes import probe_snes
        snes = probe_snes(r)
        if snes is not None: return snes
        return Image("unknown","unknown","unknown","unknown",warnings=["No supported executable header was detected. Raw arcade dumps need a CPU, load map, and bank/ROM layout."])
    finally: r.close()


def extract_member(archive, member, output):
    safe_member(member)
    with Path(archive).open("rb") as stream:
        if stream.read(len(sevenzip.MAGIC)) == sevenzip.MAGIC:
            return sevenzip.extract(archive, member, output, safe_member)
    with zipfile.ZipFile(archive) as z:
        info=z.getinfo(member)
        if stat.S_ISLNK(info.external_attr>>16) or info.is_dir(): raise FormatError("Select a regular archive file")
        target=Path(output)
        if target.exists(): raise FormatError("Extraction output already exists")
        target.parent.mkdir(parents=True,exist_ok=True)
        try:
            with z.open(info) as source,target.open("xb") as dest:
                for block in iter(lambda:source.read(1024*1024),b""): dest.write(block)
        except BaseException:
            target.unlink(missing_ok=True);raise
    return target

"""Local Sega CD initial boot-record reader; never loads or executes a CPU."""
from __future__ import annotations

from contextlib import contextmanager
import hashlib
import json
from pathlib import Path
import re
import stat
import struct
import tempfile


_SIGNATURE = b"SEGADISCSYSTEM"
_RAW_SYNC = b"\x00" + b"\xff"*10 + b"\x00"
_SECTOR_BYTES = 2048
_BOOT_SECTORS = 16
_WINDOW = _SECTOR_BYTES*_BOOT_SECTORS
_CUE_FILE = re.compile(r'FILE "([^"\\/:<>|?*\x00-\x1f]+)" BINARY',re.IGNORECASE)
_CUE_TRACK = re.compile(r'TRACK ([0-9]{2}) (MODE1/(?:2048|2352)|AUDIO)',re.IGNORECASE)
_CUE_INDEX = re.compile(r'INDEX (0[01]) ([0-9]{2}):([0-9]{2}):([0-9]{2})',re.IGNORECASE)


class SegaCDError(ValueError):
    """Invalid or unsupported Sega CD boot layout."""


@contextmanager
def _regular(path):
    if path.is_symlink() or not path.is_file():
        raise SegaCDError("Select a plain local Sega CD input file, not a link")
    import os
    fd=os.open(path,os.O_RDONLY|getattr(os,"O_BINARY",0)|getattr(os,"O_NOFOLLOW",0)|getattr(os,"O_NONBLOCK",0))
    with os.fdopen(fd,"rb") as stream:
        info=os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode):
            raise SegaCDError("Input is not a regular Sega CD file")
        yield stream,info.st_size


def _cue(path):
    """Read first data track; do not open later/audio files."""
    with _regular(path) as (stream,size):
        if size>65536:
            raise SegaCDError("CUE is too large to inspect")
        try:
            rows=stream.read(65537).decode("utf-8-sig").splitlines()
        except UnicodeError as error:
            raise SegaCDError("CUE must be ASCII or UTF-8") from error
    first_file=None; tracks=[]
    for raw in rows:
        line=raw.lstrip(" \t")
        if not line or line.upper().startswith(("REM ","TITLE ","PERFORMER ","CATALOG ")):
            continue
        line=line.rstrip(" \t")
        m=_CUE_FILE.fullmatch(line)
        if m:
            if first_file is not None:
                if first_file.casefold()==m[1].casefold():
                    raise SegaCDError("CUE reuses the first data file ambiguously")
                # Later FILE declarations are not used or read.
                break
            first_file=m[1]
            if first_file in (".","..") or first_file.startswith(".") or first_file.rstrip(" .")!=first_file:
                raise SegaCDError("Unsafe CUE data-file name")
            if re.fullmatch(r"(?:CON|PRN|AUX|NUL|CLOCK\$|CONIN\$|CONOUT\$|COM[0-9¹²³]|LPT[0-9¹²³])", first_file.split(".",1)[0].rstrip(" "),re.I):
                raise SegaCDError("Unsafe CUE data-file name")
            continue
        m=_CUE_TRACK.fullmatch(line)
        if m:
            if first_file is None or int(m[1])!=len(tracks)+1:
                raise SegaCDError("CUE first file must start with sequential track 01")
            tracks.append((m[2].upper(),{}))
            continue
        m=_CUE_INDEX.fullmatch(line)
        if m and tracks:
            indexes=tracks[-1][1]
            index,minutes,seconds,frames=map(int,m.groups())
            if seconds>=60 or frames>=75 or index in indexes or (index==0 and 1 in indexes):
                raise SegaCDError("CUE uses an invalid or ambiguous index")
            indexes[index]=(minutes*60+seconds)*75+frames
            continue
        raise SegaCDError("Unsupported CUE directive or data-file path")
    if not first_file or not tracks or tracks[0][0] not in ("MODE1/2048","MODE1/2352") or tracks[0][1]!={1:0}:
        raise SegaCDError("CUE must begin with a MODE1 data track at INDEX 01 00:00:00")
    block=int(tracks[0][0].split("/")[1]);bound=None;previous=0
    for mode,ix in tracks[1:]:
        if block!=2352 or mode!="AUDIO" or 1 not in ix or ix.get(0,ix[1])<=previous or ix.get(0,ix[1])>ix[1]:
            raise SegaCDError("Later tracks in the same file must be ordered raw AUDIO indexes")
        if bound is None:
            bound=ix.get(0,ix[1])
        previous=ix[1]
    return path.parent/first_file,block,bound,previous


def _bcd(msf):
    if any((v>>4)>9 or (v&15)>9 for v in msf):
        raise SegaCDError("Raw CD sector address is not valid BCD")
    m,s,f=((v>>4)*10+(v&15) for v in msf)
    if s>=60 or f>=75:
        raise SegaCDError("Raw CD sector address is outside an MSF minute")
    return (m*60+s)*75+f


def _normalized(source,layout):
    source=Path(source)
    if layout not in ("auto","cue","iso2048","raw2352"):
        raise SegaCDError("Expected auto, cue, iso2048 or raw2352")
    is_cue=layout=="cue" or (layout=="auto" and source.suffix.lower()==".cue")
    block={"iso2048":2048,"raw2352":2352}.get(layout)
    path,bound,last=source,None,0
    if is_cue:
        path,block,bound,last=_cue(source)
    with _regular(path) as (stream,size):
        if block is None:
            head=stream.read(32)
            if head[:16].rstrip(b" \0")==_SIGNATURE:
                block=2048
            elif head[:12]==_RAW_SYNC and head[16:32].rstrip(b" \0")==_SIGNATURE:
                block=2352
            else:
                raise SegaCDError("No supported Sega CD Mode 1 header begins the data track")
            stream.seek(0)
        if size%block:
            raise SegaCDError("Sega CD data file ends with a truncated sector")
        count=size//block
        if last>=count or (bound is not None and bound>=count):
            raise SegaCDError("CUE track index is outside the data file")
        track_end=count if bound is None else bound
        if track_end<_BOOT_SECTORS:
            raise SegaCDError("The first data track is shorter than the 16 boot sectors")
        data=bytearray()
        for i in range(_BOOT_SECTORS):
            row=stream.read(block)
            if len(row)!=block:
                raise SegaCDError("Data file changed during the initial boot read")
            if block==2352:
                if row[:12]!=_RAW_SYNC or row[15]!=1 or _bcd(row[12:15])!=i+150:
                    raise SegaCDError(f"Raw sector {i} is not the expected sequential Mode 1 sector")
                row=row[16:16+_SECTOR_BYTES]
            data.extend(row)
    return bytes(data),block,track_end,is_cue


def _plan(source,layout):
    boot,block,end,from_cue=_normalized(source,layout)
    if boot[:16].rstrip(b" \0")!=_SIGNATURE:
        raise SegaCDError("The initial data track has no SEGADISCSYSTEM boot block")
    spans=[]
    for at,role,cpu in ((0x30,"ip","main-m68k"),(0x40,"sp","sub-m68k")):
        start,length,entry,ram=struct.unpack_from(">4I",boot,at)
        # The conservative subset uses sector-aligned logical offsets wholly in
        # the boot window. Preserve other fields, do not turn them into CPU PCs.
        if start<_SECTOR_BYTES or start%_SECTOR_BYTES or length<2 or start+length>len(boot):
            raise SegaCDError(f"{role.upper()} is not a bounded sector-aligned initial boot record")
        if any(start<prior["logical_offset"]+prior["length"] and prior["logical_offset"]<start+length for prior in spans):
            raise SegaCDError("Initial IP/SP boot record spans overlap")
        spans.append({"role":role,"cpu":cpu,"logical_offset":start,"length":length,
            "declared_entry_field":entry,"declared_work_ram_field":ram,
            "sha256":hashlib.sha256(boot[start:start+length]).hexdigest()})
    return boot,{"schema":"porttool.segacd-boot/1","system":"sega-cd",
        "layout":f"mode1/{block}","first_track_sectors":end,"from_cue":from_cue,
        "boot_sha256":hashlib.sha256(boot).hexdigest(),"boot_window_bytes":len(boot),
        "records":spans,"stages":{"boot_records_verified":True,"recovered":False,
                                  "compiled":False,"gameplay_verified":False},
        "limits":["No CPU load address or executable coverage is inferred from these records.",
                  "No BIOS, later overlays, disk/CDDA playback, launch, or emulator is supplied.",
                  "Raw sector framing is checked; EDC and ECC are not certified."]}


def inspect_segacd(source,layout="auto"):
    """Return only a bounded, metadata-only plan (no embedded text or paths)."""
    return _plan(source,layout)[1]


def extract_segacd(source,output,expected_boot_sha256,layout="auto"):
    """Stage the two reviewed local records; never infer runtime CPU addresses."""
    if not isinstance(expected_boot_sha256,str) or not re.fullmatch(r"[0-9a-f]{64}",expected_boot_sha256):
        raise SegaCDError("Supply the exact reviewed boot-window SHA-256")
    boot,plan=_plan(source,layout)
    if plan["boot_sha256"]!=expected_boot_sha256:
        raise SegaCDError("Sega CD boot window changed since review")
    dest=Path(output).absolute()
    if dest.exists() or dest.is_symlink() or not dest.parent.is_dir():
        raise SegaCDError("Select a new extraction directory under an existing parent")
    with tempfile.TemporaryDirectory(prefix=".segacd-",dir=dest.parent) as tmp:
        stage=Path(tmp)/"boot";stage.mkdir()
        for record in plan["records"]:
            start,length=record["logical_offset"],record["length"]
            name=record["role"]+".bin"
            (stage/name).write_bytes(boot[start:start+length])
            record["file"]=name
        (stage/"boot-plan.json").write_text(json.dumps(plan,indent=2,sort_keys=True)+"\n",encoding="utf-8")
        if dest.exists() or dest.is_symlink():
            raise SegaCDError("Extraction destination became occupied")
        stage.rename(dest)
    return plan

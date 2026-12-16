"""Static ARM7TDMI direct-branch subset and a local GBA Mode 3 browser host."""
import argparse
import hashlib
import json
import subprocess
from pathlib import Path
from .formats import probe

BASE = 0x08000000


def static_arm(rom, *, diagnostic=False):
    """Compile supported ROM instructions once; the browser never sees guest opcodes."""
    def word(addr):
        off = addr - BASE
        if off < 0 or off+4 > len(rom) or addr & 3:
            raise ValueError(f"Invalid aligned ARM ROM access at {addr:#010x}")
        return int.from_bytes(rom[off:off+4], "little")

    pending = [BASE]
    cases = {}
    def successor(addr):
        if addr != BASE and not BASE+0xc0 <= addr <= BASE+len(rom)-4:
            raise ValueError(f"ARM branch leaves ROM program range at {addr:#010x}")
        if addr not in cases:
            pending.append(addr)
        return f"pc={addr}; continue;"

    while pending:
        addr = pending.pop()
        if addr in cases:
            continue
        if len(cases) >= 10000:
            raise ValueError("Static ARM program exceeds 10,000 reachable instructions")
        ins = word(addr)
        cond = ins >> 28
        if ins & 0x0f000000 == 0x0a000000 and cond in (0,1,11,14):
            delta = ins & 0xffffff
            delta -= (1<<24) if delta & 0x800000 else 0
            branch = successor(addr+8+4*delta)
            cases[addr] = branch if cond == 14 else f"if ({('z' if cond==0 else '!z' if cond==1 else 'n !== v')}) {{ {branch} }} {successor(addr+4)}"
            continue
        if cond != 14:
            raise ValueError(f"Unsupported ARM condition at {addr:#010x}")
        rd, rn = (ins >> 12)&15, (ins >> 16)&15
        if ins == 0xef050000:
            cases[addr] = successor(addr+4).replace("continue;", "return;")
            continue
        if ins & 0x0ffffff0 == 0x012fff10:
            if not diagnostic or (ins & 15) == 15:
                raise ValueError(f"Unsupported indirect ARM BX at {addr:#010x}")
            cases[addr] = f"return {{boundary:'indirect-bx',pc,target:r[{ins&15}]}};"
            continue
        if ins & 0x0ffffff0 == 0x0129f000 and (ins & 15) < 15:
            body = f"writeCpsrFc(r[{ins&15}]);"
        elif ins & 0x0ff0fff0 == 0x01500000 and rn < 15 and (ins & 15) < 15:
            body = f"compare(r[{rn}],r[{ins&15}]);"
        elif ins & 0x0fff0fff == 0x01a0000f and rd < 15:
            body = f"r[{rd}]={addr+8};"
        elif ins & 0x0fff0000 == 0x059f0000 and rd < 15:
            body = f"r[{rd}]={word(addr+8+(ins&4095))};"
        elif ins & 0x0f600000 == 0x04000000 and rd < 15 and rn < 15 and rd != rn:
            delta = (ins&4095)*(1 if ins&0x00800000 else -1)
            body = (f"r[{rd}]=read32(r[{rn}]);" if ins&0x00100000
                    else f"write32(r[{rn}],r[{rd}]);")
            body += f" r[{rn}]=(r[{rn}]+({delta}))>>>0;"
        elif ins & 0x0ff00000 == 0x05800000 and rd < 15 and rn < 15:
            body = f"write32((r[{rn}]+{ins&4095})>>>0,r[{rd}]);"
        elif ins & 0x0e4000f0 == 0x004000b0 and ins & 0x01000000 and not ins & 0x00200000 and rd < 15 and rn < 15:
            delta = ((ins >> 4)&0xf0) | (ins&15)
            expr = f"(r[{rn}]{'+' if ins & 0x00800000 else '-'}{delta})>>>0"
            body = (f"r[{rd}]=read16({expr});" if ins & 0x00100000
                    else f"write16({expr}, r[{rd}]&65535);")
        elif ins & 0x0e000000 == 0x02000000:
            op = (ins >> 21)&15
            sets_flags = bool(ins&0x00100000)
            imm=ins&255
            rot=(ins>>7)&30
            imm=((imm>>rot)|(imm<<(32-rot))) & 0xffffffff
            if op == 13 and not sets_flags and rd < 15 and rn == 0:
                body=f"r[{rd}]={imm};"
            elif op in (2,4) and not sets_flags and rd < 15 and rn < 15:
                body=f"r[{rd}]=(r[{rn}]{'+' if op==4 else '-'}{imm})>>>0;"
            elif op in (8,10) and sets_flags and rd == 0 and rn < 15:
                if op == 10:
                    body=f"compare(r[{rn}],{imm});"
                elif rot:
                    raise ValueError(f"Unsupported rotated flag-setting logical operation at {addr:#010x}")
                else:
                    body=f"test(r[{rn}],{imm});"
            else:
                raise ValueError(f"Unsupported ARM immediate ALU operation at {addr:#010x}")
        else:
            raise ValueError(f"Unsupported ARM instruction {ins:#010x} at {addr:#010x}")
        cases[addr] = body+" "+successor(addr+4)
    return "\n".join(f"case {addr}: {code}" for addr, code in sorted(cases.items())), len(cases)


BOOT = """
let n=false,v=false,c=false,z=false,cpuMode=0x1f,irqMask=false,fiqMask=false;
let irqSp=0, irqLr=0, sysSp=0, sysLr=0;
const ewram=new DataView(new ArrayBuffer(0x40000)), iwram=new DataView(new ArrayBuffer(0x8000));
let romRead32=null, romReads=0, ramWrites=0;
function writeCpsrFc(value) {
 const next=value&31;
 if((next!==0x12 && next!==0x1f) || (value&0x20)) throw Error('Unsupported CPSR mode/state '+value.toString(16));
 if(cpuMode!==next){
  if(cpuMode===0x12){irqSp=r[13];irqLr=r[14];r[13]=sysSp;r[14]=sysLr;}
  else{sysSp=r[13];sysLr=r[14];r[13]=irqSp;r[14]=irqLr;}
 }
 cpuMode=next;irqMask=!!(value&128);fiqMask=!!(value&64);
 n=!!(value&0x80000000);z=!!(value&0x40000000);c=!!(value&0x20000000);v=!!(value&0x10000000);
}
function compare(a,b) {
 const delta=(a-b)>>>0;n=!!(delta&0x80000000);z=delta===0;c=a>=b;
 v=!!((a^b)&(a^delta)&0x80000000);
}
function test(a,b) { const result=a&b;n=result<0;z=result===0; }
function wram(address) {
 if(address&3) throw Error('Unaligned word access '+address.toString(16));
 if(address>=0x02000000 && address<0x02040000)return [ewram,address-0x02000000];
 if(address>=0x03000000 && address<0x03008000)return [iwram,address-0x03000000];
 return null;
}
function read32(address) {
 const ram=wram(address);
 if(ram)return ram[0].getUint32(ram[1],true);
 if(romRead32 && address>=0x08000000){const word=romRead32(address);romReads++;return word;}
 throw Error('Unmapped word read '+address.toString(16));
}
function write32(address,value) {
 const ram=wram(address);
 if(!ram)throw Error('Unmapped word write '+address.toString(16));
 ram[0].setUint32(ram[1],value,true);ramWrites++;
}
"""

HOST = """<!doctype html><meta charset=utf-8><title>GBA Mode 3 static port</title>
<style>body{background:#151923;color:white;font:16px system-ui;text-align:center}canvas{width:min(96vw,960px);image-rendering:pixelated;border:1px solid #8992a6}</style>
<h1>GBA Mode 3 static port</h1><canvas width=240 height=160 aria-label="GBA framebuffer"></canvas>
<p>Use the arrow keys.</p><p id=status role=status></p><script>
const canvas=document.querySelector('canvas'), screen=canvas.getContext('2d'), status=document.getElementById('status');
const frame=new Uint16Array(240*160), pixels=screen.createImageData(240,160), r=new Uint32Array(16);
const keymap={ArrowRight:16,ArrowLeft:32,ArrowUp:64,ArrowDown:128};
let mode=0, key=0x3ff, pc=0x08000000;
@BOOT@
addEventListener('keydown',e=>{if(keymap[e.key]){key&=~keymap[e.key];e.preventDefault();}});
addEventListener('keyup',e=>{if(keymap[e.key]) key|=keymap[e.key];});
addEventListener('blur',()=>{key=0x3ff;});
function read16(address) {
 if(address===0x04000130) return key;
 throw Error('Unmapped halfword read '+address.toString(16));
}
function write16(address,value) {
 if(address===0x04000000) {if(value!==0x403) throw Error('Only Mode 3 BG2 is supported');mode=value;return;}
 if(mode===0x403 && address>=0x06000000 && address<0x06000000+frame.length*2 && !(address&1)){
  frame[(address-0x06000000)/2]=value;return;
 }
 throw Error('Unmapped halfword write '+address.toString(16));
}
function tick() {
 for(let budget=150000;budget>0;--budget) switch(pc) {
 @BLOCKS@
 default: throw Error('Unresolved ARM target '+pc.toString(16));
 }
 throw Error('No VBlank yield within static frame budget');
}
function render() {
 for(let i=0;i<frame.length;i++){const c=frame[i],a=i*4;
  pixels.data[a]=Math.round((c&31)*255/31);
  pixels.data[a+1]=Math.round(((c>>5)&31)*255/31);
  pixels.data[a+2]=Math.round(((c>>10)&31)*255/31);pixels.data[a+3]=255;
 }
 screen.putImageData(pixels,0,0);
}
function loop(){try{tick();render();status.textContent='Running';requestAnimationFrame(loop);}
 catch(e){status.textContent=e.message;}}
requestAnimationFrame(loop);
</script>
"""


def build_web(rom_path, out_path):
    image=probe(rom_path)
    if image.format != "gba-rom":
        raise ValueError("Expected a verified GBA cartridge header")
    rom=Path(rom_path).read_bytes()
    code,count=static_arm(rom)
    with Path(out_path).open("x",encoding="utf-8",newline="\n") as f:
        f.write(HOST.replace("@BLOCKS@",code).replace("@BOOT@",BOOT))
    return {"source_sha256":hashlib.sha256(rom).hexdigest(),"instructions":count,
            "backend":"arm7-static-gba-mode3","gameplay_verified":False}


def diagnose_startup(rom_path, grant_ranges, node="node"):
    """Execute compiled boot code with explicit ROM data-read grants, never an interpreter."""
    path=Path(rom_path).resolve()
    if probe(path).format != "gba-rom":
        raise ValueError("Expected a verified GBA cartridge header")
    rom=path.read_bytes()
    if not isinstance(grant_ranges,(list,tuple)) or len(grant_ranges)>16:
        raise ValueError("At most 16 reviewed ROM read ranges are allowed")
    for item in grant_ranges:
        if (not isinstance(item,(list,tuple)) or len(item)!=2 or
            any(type(v) is not int or v&3 for v in item) or
            not BASE <= item[0] < item[1] <= BASE+len(rom)):
            raise ValueError("ROM grants must specify aligned in-ROM start and exclusive end")
    code,count=static_arm(rom,diagnostic=True)
    glue="""
const fs=require('node:fs'), crypto=require('node:crypto');
const [path,grants,hash] = JSON.parse(process.argv[2]);
const rom=fs.readFileSync(path);
if(crypto.createHash('sha256').update(rom).digest('hex')!==hash)throw Error('ROM changed since static analysis');const r=new Uint32Array(16);let pc=0x08000000;
""" + BOOT + """
romRead32 = address => {
 if(!grants.some(([lo,hi])=>address>=lo && address+4<=hi))
  throw Error('ROM read outside reviewed grants '+address.toString(16));
 return rom.readUInt32LE(address-0x08000000);
};
function read16(){throw Error('Halfword device access is out of boot diagnostic scope');}
function write16(){throw Error('Halfword device access is out of boot diagnostic scope');}
function tick(){
 for(let budget=150000;budget>0;--budget) switch(pc){
""" + code + """
 default: throw Error('Unresolved ARM target '+pc.toString(16));
 }
 throw Error('Startup exhausted its instruction budget');
}
try{
 const result=tick() || {boundary:'vblank'};
 console.log(JSON.stringify({...result,cpu_mode:cpuMode,sp:r[13],lr:r[14],irq_sp:irqSp,
   irq_mask:irqMask,fiq_mask:fiqMask,rom_reads:romReads,ram_writes:ramWrites}));
}catch(e){console.log(JSON.stringify({boundary:'runtime-limit',pc,message:e.message,
     rom_reads:romReads,ram_writes:ramWrites}));}
"""
    if len(glue)>2_000_000:
        raise ValueError("Static startup diagnostic source exceeds the local execution bound")
    proc=subprocess.run([node,"-",json.dumps([str(path),grant_ranges,hashlib.sha256(rom).hexdigest()])],input=glue,
                        text=True,capture_output=True,timeout=10,check=False)
    if proc.returncode:
        raise ValueError("Startup diagnostic failed: "+proc.stderr[-500:].strip())
    return {**json.loads(proc.stdout),"instructions":count,"gameplay_verified":False}


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("rom",type=Path)
    parser.add_argument("output",type=Path,nargs="?")
    parser.add_argument("--diagnose-startup",action="store_true")
    parser.add_argument("--grant-rom-read",action="append",default=[],metavar="START:END")
    parser.add_argument("--node",default="node")
    args=parser.parse_args(argv)
    try:
        if args.diagnose_startup:
            if args.output is not None:
                raise ValueError("Startup diagnostics do not write a game output")
            grants=[tuple(int(word,0) for word in item.split(":")) for item in args.grant_rom_read]
            print(json.dumps(diagnose_startup(args.rom,grants,args.node)))
        else:
            if args.output is None or args.grant_rom_read:
                raise ValueError("Specify an output HTML path, or use --diagnose-startup")
            print(json.dumps(build_web(args.rom,args.output)))
    except (OSError,ValueError,subprocess.TimeoutExpired) as exc:
        parser.exit(1,f"Port Tool: {exc}\n")
    return 0


if __name__=="__main__":
    raise SystemExit(main())

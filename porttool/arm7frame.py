"""Static ARM7TDMI direct-branch subset and a local GBA Mode 3 browser host."""
import argparse
import hashlib
import json
from pathlib import Path
from .formats import probe

BASE = 0x08000000


def static_arm(rom):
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
        if ins & 0x0f000000 == 0x0a000000 and cond in (0,1,14):
            delta = ins & 0xffffff
            delta -= (1<<24) if delta & 0x800000 else 0
            branch = successor(addr+8+4*delta)
            cases[addr] = branch if cond == 14 else f"if ({'!' if cond == 1 else ''}z) {{ {branch} }} {successor(addr+4)}"
            continue
        if cond != 14:
            raise ValueError(f"Unsupported ARM condition at {addr:#010x}")
        rd, rn = (ins >> 12)&15, (ins >> 16)&15
        if ins == 0xef050000:
            cases[addr] = successor(addr+4).replace("continue;", "return;")
            continue
        if ins & 0x0fff0000 == 0x059f0000 and rd < 15:
            body = f"r[{rd}]={word(addr+8+(ins&4095))};"
        elif ins & 0x0e4000f0 == 0x004000b0 and ins & 0x01000000 and not ins & 0x00200000 and rd < 15 and rn < 15:
            delta = ((ins >> 4)&0xf0) | (ins&15)
            expr = f"(r[{rn}]{'+' if ins & 0x00800000 else '-'}{delta})>>>0"
            body = (f"r[{rd}]=read16({expr});" if ins & 0x00100000
                    else f"write16({expr}, r[{rd}]&65535);")
        elif ins & 0x0e000000 == 0x02000000 and not ins & 0xf00:
            op = (ins >> 21)&15
            sets_flags = bool(ins&0x00100000)
            imm=ins&255
            if op == 13 and not sets_flags and rd < 15 and rn == 0:
                body=f"r[{rd}]={imm};"
            elif op in (2,4) and not sets_flags and rd < 15 and rn < 15:
                body=f"r[{rd}]=(r[{rn}]{'+' if op==4 else '-'}{imm})>>>0;"
            elif op in (8,10) and sets_flags and rd == 0 and rn < 15:
                body=f"z={'(r['+str(rn)+']&'+str(imm)+')===0' if op==8 else 'r['+str(rn)+']==='+str(imm)};"
            else:
                raise ValueError(f"Unsupported ARM immediate ALU operation at {addr:#010x}")
        else:
            raise ValueError(f"Unsupported ARM instruction {ins:#010x} at {addr:#010x}")
        cases[addr] = body+" "+successor(addr+4)
    return "\n".join(f"case {addr}: {code}" for addr, code in sorted(cases.items())), len(cases)


HOST = """<!doctype html><meta charset=utf-8><title>GBA Mode 3 static port</title>
<style>body{background:#151923;color:white;font:16px system-ui;text-align:center}canvas{width:min(96vw,960px);image-rendering:pixelated;border:1px solid #8992a6}</style>
<h1>GBA Mode 3 static port</h1><canvas width=240 height=160 aria-label="GBA framebuffer"></canvas>
<p>Use the arrow keys.</p><p id=status role=status></p><script>
const canvas=document.querySelector('canvas'), screen=canvas.getContext('2d'), status=document.getElementById('status');
const frame=new Uint16Array(240*160), pixels=screen.createImageData(240,160), r=new Uint32Array(16);
const keymap={ArrowRight:16,ArrowLeft:32,ArrowUp:64,ArrowDown:128};
let mode=0, key=0x3ff, z=false, pc=0x08000000;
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
 for(let budget=20000;budget>0;--budget) switch(pc) {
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
        f.write(HOST.replace("@BLOCKS@",code))
    return {"source_sha256":hashlib.sha256(rom).hexdigest(),"instructions":count,
            "backend":"arm7-static-gba-mode3","gameplay_verified":False}


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("rom",type=Path)
    parser.add_argument("output",type=Path)
    args=parser.parse_args(argv)
    try:
        print(json.dumps(build_web(args.rom,args.output)))
    except (OSError,ValueError) as exc:
        parser.exit(1,f"Port Tool: {exc}\n")
    return 0


if __name__=="__main__":
    raise SystemExit(main())

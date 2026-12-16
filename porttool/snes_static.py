"""Statically translate a closed, emulation-mode SNES homebrew subset to a web player."""
import argparse
import hashlib
import json
from pathlib import Path

INPUTS = {0x4212: "0", 0x4218: "(buttons&255)", 0x4219: "((buttons>>>8)&255)"}
OUTPUTS = {0x2100: "brightness=_v", 0x2121: "index=_v;phase=0",
           0x2122: "writeColor(_v)", 0x4200: "/* host controller refresh */"}

def translate(rom):
    """Only support an auditable single-bank LoROM layout and static control flow."""
    if len(rom) != 32768 or rom[0x7fd5] not in (0x20, 0x30):
        raise ValueError("Expected a single-bank 32 KiB LoROM image")
    start = int.from_bytes(rom[0x7ffc:0x7ffe],"little")
    stack, blocks, occupied = [start], {}, {}
    while stack:
        pc=stack.pop()
        if pc in blocks:
            continue
        if not 0x8000 <= pc < 0xffc0 or len(blocks) >= 4096:
            raise ValueError("Control flow escaped the bounded LoROM code window")
        offset=pc-0x8000
        op=rom[offset]
        width={0x78:1,0x18:1,0xea:1,0xcb:1,0xa9:2,0x29:2,0xf0:2,0xd0:2,
               0xad:3,0x8d:3,0x9c:3,0x4c:3}.get(op)
        if width is None or pc+width > 0xffc0:
            raise ValueError(f"Unsupported or truncated instruction {op:02x} at {pc:04x}")
        if any(a in occupied for a in range(pc,pc+width)):
            raise ValueError(f"Overlapping decoded instructions at {pc:04x}")
        for a in range(pc,pc+width):
            occupied[a]=pc
        next_pc=pc+width
        targets=[next_pc]
        hop=f"return {next_pc};"
        expr=""
        value=rom[offset+1] if width>1 else 0
        addr=int.from_bytes(rom[offset+1:offset+3],"little") if width==3 else 0
        if op==0xa9:
            expr=f"a={value};z=a===0;"
        elif op==0x29:
            expr=f"a&={value};z=a===0;"
        elif op==0xad:
            if addr not in INPUTS:
                raise ValueError(f"Unsupported SNES read: {addr:04x}")
            expr=f"a={INPUTS[addr]};z=a===0;"
        elif op in (0x8d,0x9c):
            if addr not in OUTPUTS:
                raise ValueError(f"Unsupported SNES write: {addr:04x}")
            expr=f"const _v={'a' if op==0x8d else '0'};{OUTPUTS[addr]};"
        elif op==0x4c:
            hop=f"return {addr};"
            targets=[addr]
        elif op in (0xf0,0xd0):
            branch=next_pc+(value-256 if value>=128 else value)
            hop=f"return {'z' if op==0xf0 else '!z'}?{branch}:{next_pc};"
            targets.append(branch)
        elif op==0xcb:
            expr="waiting=true;"
        blocks[pc]=expr+hop
        stack.extend(targets)
    if not any("waiting=true" in body for body in blocks.values()):
        raise ValueError("No reachable WAI frame boundary")
    # An address dispatch table selects already compiled JS, not ROM opcodes.
    funcs=",\n".join(f"{pc}:()=>{{{body}}}" for pc,body in sorted(blocks.items()))
    js=f'''export function makeMachine(){{
let a=0,z=false,pc={start},buttons=0,waiting=false,brightness=0,index=0,phase=0,low=0;
const colors=new Uint16Array(256);
function writeColor(value){{if(!phase){{low=value;phase=1;}}else{{colors[index]=low|((value&127)<<8);index=(index+1)&255;phase=0;}}}}
const blocks={{{funcs}}};
return {{frame(input=0){{
 buttons=input;waiting=false;
 for(let remaining=8192;remaining>0;remaining--){{
  const step=blocks[pc];if(!step)throw Error("No static block at address "+pc);
  pc=step();if(waiting){{
    const c=colors[0], b=(brightness&128)?0:(brightness&15)/15;
    return [c&31,(c>>>5)&31,(c>>>10)&31].map(v=>Math.round(v*255/31*b));
  }}
 }}
 throw Error("No frame boundary within the static execution limit");
}}}};
}}
'''
    return js, {"reset":start,"static_instruction_count":len(blocks)}

HTML = '''<!doctype html><html lang="en"><meta charset="utf-8"><title>SNES static player</title>
<style>body{background:#191919;color:#fff;font:1rem sans-serif;text-align:center}canvas{width:min(75vw,768px);height:auto;image-rendering:pixelated}</style>
<h1>SNES static player</h1><canvas width="256" height="224" aria-label="SNES backdrop"></canvas><p>Press Z for the SNES A button.</p><p role="status"></p>
<script type="module">
import {makeMachine} from './game.mjs';
const machine=makeMachine(),ctx=document.querySelector('canvas').getContext('2d'),status=document.querySelector('[role=status]');
let pressed=false;
addEventListener('keydown',e=>{if(e.code==='KeyZ')pressed=true;});
addEventListener('keyup',e=>{if(e.code==='KeyZ')pressed=false;}); addEventListener('blur',()=>pressed=false);
function frame(){try{ctx.fillStyle='rgb('+machine.frame(pressed?128:0).join(',')+')';ctx.fillRect(0,0,256,224);requestAnimationFrame(frame);}catch(e){status.textContent=e.message;}}
requestAnimationFrame(frame);
</script></html>'''

def build_snes_static(source, output):
    source, output=Path(source),Path(output)
    with source.open("rb") as f:
        rom=f.read(32769)
    source_code, metadata=translate(rom)
    output.mkdir()
    (output/"game.mjs").write_text(source_code,encoding="utf-8")
    (output/"index.html").write_text(HTML,encoding="utf-8")
    result={**metadata,"source_sha256":hashlib.sha256(rom).hexdigest(),
            "target":"web","backend":"snes-static-bootstrap","gameplay_verified":False,
            "scope":"one 32 KiB emulation-mode LoROM with WAI-frame CGRAM backdrop and A button"};
    (output/"receipt.json").write_text(json.dumps(result,indent=2)+"\n",encoding="utf-8")
    return result

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input",type=Path)
    parser.add_argument("output",type=Path)
    args=parser.parse_args()
    try:
        print(json.dumps(build_snes_static(args.input,args.output),indent=2))
    except (OSError,ValueError) as e:
        parser.exit(1,f"{e}\n")

if __name__=="__main__":
    main()

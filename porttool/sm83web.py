"""Package a statically recovered ROM-only GB/GBC startup frame for localhost play."""
from __future__ import annotations

import argparse
import base64
import json
from pathlib import Path
import shutil
import subprocess
import tempfile

from .sm83static import emit_startup


WRAPPER = """#include <stdint.h>
int porttool_sm83_startup(void *, uint8_t (*)(void *,uint16_t),
                         void (*)(void *,uint16_t,uint8_t),unsigned);
__attribute__((import_module("gb"), import_name("read8"))) extern int read8(int);
__attribute__((import_module("gb"), import_name("write8"))) extern void write8(int,int);
static uint8_t read_bus(void *x, uint16_t a) {(void)x;return (uint8_t)read8(a);}
static void write_bus(void *x,uint16_t a,uint8_t v) {(void)x;write8(a,v);}
int frame(void) {return porttool_sm83_startup(0,read_bus,write_bus,50000);}
"""

HTML = """<!doctype html><meta charset=utf-8><title>Static GB/GBC player</title>
<style>body{text-align:center;background:#15202b;color:#fff;font:16px system-ui}canvas{width:min(96vw,800px);image-rendering:pixelated;border:1px solid #889}</style>
<h1>Static Game Boy player</h1><canvas width=160 height=144 aria-label="Game Boy framebuffer"></canvas>
<p>Arrow keys</p><p id=status role=status>Loading</p><script>
const color=@COLOR@, canvas=document.querySelector('canvas'), display=canvas.getContext('2d');
const pixels=display.createImageData(160,144), status=document.getElementById('status');
const vram=[new Uint8Array(8192),new Uint8Array(8192)], palette=new Uint8Array(64), ram=new Uint8Array(8192);
let lcd=0, pal=0, keys=15, sel=0x30, bank=0, pi=0;
const buttons={ArrowRight:1,ArrowLeft:2,ArrowUp:4,ArrowDown:8};
addEventListener('keydown',e=>{if(buttons[e.key]){keys&=~buttons[e.key];e.preventDefault();}});
addEventListener('keyup',e=>{if(buttons[e.key])keys|=buttons[e.key]});
addEventListener('blur',()=>{keys=15;});
function read8(a) {
 if(a===0xff00)return 0xc0|sel|((sel&16)?15:keys);
 if(a>=0xc000&&a<0xe000)return ram[a-0xc000];
 if(a>=0x8000&&a<0xa000)return vram[bank][a-0x8000];
 throw Error('Unmapped GB read '+a.toString(16));
}
function write8(a,v) {
 if(a>=0x8000&&a<0xa000){vram[bank][a-0x8000]=v;return;}
 if(a>=0xc000&&a<0xe000){ram[a-0xc000]=v;return;}
 if(a===0xff00){sel=v&0x30;return;}
 if(a===0xff40){if(v!==0x91&&v!==0)throw Error('Only unsigned BG tiles at 9800h are supported');lcd=v;return;}
 if(a===0xff47){pal=v;return;}
 if(color&&a===0xff4f){bank=v&1;return;}
 if(color&&a===0xff68){pi=v&0xbf;return;}
 if(color&&a===0xff69){palette[pi&63]=v;if(pi&128)pi=128|((pi+1)&63);return;}
 throw Error('Unmapped GB write '+a.toString(16));
}
function draw(){
 for(let y=0;y<144;y++)for(let x=0;x<160;x++){
  const t=0x1800+(y>>3)*32+(x>>3), attr=color?vram[1][t]:0;
  const a=vram[0][t]*16+((attr&64)?7-(y&7):y&7)*2, b=(attr&32)?x&7:7-(x&7);
  const data=vram[(attr>>3)&1], index=((data[a]>>b)&1)|(((data[a+1]>>b)&1)<<1);
  const k=(y*160+x)*4;
  if(!lcd){pixels.data.fill(255,k,k+3);}
  else if(color){
   const p=(attr&7)*8+index*2, rgb=palette[p]|(palette[p+1]<<8);
   for(let n=0;n<3;n++)pixels.data[k+n]=Math.round(((rgb>>(n*5))&31)*255/31);
  }else{pixels.data.fill(255-85*((pal>>(index*2))&3),k,k+3);}
  pixels.data[k+3]=255;
 }
 display.putImageData(pixels,0,0);
}
WebAssembly.instantiate(Uint8Array.from(atob('@WASM@'), c=>c.charCodeAt(0)),{gb:{read8,write8}})
.then(({instance})=>{function render(){try{
 if(instance.exports.frame()!==0)throw Error('Static frame exceeded its instruction budget');
 draw();status.textContent=color?'Running CGB':'Running GB';requestAnimationFrame(render);
 }catch(e){status.textContent=e.message;}}
 requestAnimationFrame(render);
}).catch(e=>{status.textContent=e.message;});
</script>
"""


def build_browser(path, output, compiler="zig"):
    path,output=Path(path),Path(output)
    with path.open("rb") as f:
        rom=f.read(32769)
    source,receipt=emit_startup(rom)
    executable=shutil.which(compiler)
    if not executable:
        raise ValueError("Configure an installed Zig or WASM-capable Clang")
    is_zig=Path(executable).stem.lower()=="zig"
    command=([executable,"cc","-target","wasm32-freestanding"] if is_zig else [executable,"--target=wasm32"])
    with tempfile.TemporaryDirectory(prefix="porttool-sm83-web-") as d:
        root=Path(d)
        c=root/"frame.c"
        c.write_text(source+"\n"+WRAPPER,encoding="utf-8")
        wasm=root/"frame.wasm"
        try:
            args=[*command,"-O2","-nostdlib","-Wl,--no-entry",
                  "-Wl,--export=frame",str(c),"-o",str(wasm)]
            build=subprocess.run(args,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,
                                 timeout=90,check=False,text=True,encoding="utf-8",errors="replace")
        except subprocess.TimeoutExpired as exc:
            raise ValueError("Static SM83 Wasm compilation exceeded 90 seconds") from exc
        if build.returncode or not wasm.is_file():
            raise ValueError("SM83 Wasm compilation failed: "+build.stdout[-500:].strip())
        color=bool(rom[0x143]&0x80)
        html=HTML.replace("@COLOR@","true" if color else "false").replace("@WASM@",base64.b64encode(wasm.read_bytes()).decode("ascii"))
        with output.open("x",encoding="utf-8",newline="\n") as f:
            f.write(html)
    return {**receipt,"platform":"gbc" if color else "gb","backend":"sm83-static-wasm-bg"}


def main(argv=None):
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("rom",type=Path);cli.add_argument("output",type=Path);cli.add_argument("--compiler","--zig",default="zig")
    args=cli.parse_args(argv)
    try: print(json.dumps(build_browser(args.rom,args.output,args.compiler)))
    except (ValueError,OSError) as exc: cli.exit(1,f"Port Tool: {exc}\n")
    return 0


if __name__=="__main__":
    raise SystemExit(main())

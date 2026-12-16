import {link} from './link.js';
import {splitDump} from './cartridge.js';
const status = document.querySelector('#status');
const button = document.querySelector('button');
const canvas = document.querySelector('canvas');
const ctx = canvas.getContext('2d', {alpha:false});
const image = ctx.createImageData(256,240);
const download = async name => {
  const response = await fetch(name); if (!response.ok) throw Error(name + ': HTTP ' + response.status);
  return await response.arrayBuffer();
};
const keys = new Map([['KeyZ',1],['KeyX',2],['ShiftLeft',4],['Enter',8],['ArrowUp',16],['ArrowDown',32],['ArrowLeft',64],['ArrowRight',128]]);
let running=false, audio, sampleAt, pressed=new Set(), tapped=new Set();
for (const type of ['keydown','keyup']) window.addEventListener(type, e => {
  if (!running || !keys.has(e.code)) return;
  e.preventDefault();
  if(type==='keydown'){ pressed.add(e.code); if(!e.repeat)tapped.add(e.code); } else pressed.delete(e.code);
});
window.addEventListener('blur',()=>{pressed.clear();tapped.clear();});
(async () => {
  const [runtime, game, romData] = await Promise.all(['runtime.wasm','game.wasm','cabinet-cart.bin'].map(download));
  const rom = new Uint8Array(romData);
  const {memory,runtime:r, game:g}=await link(runtime,game,rom);
  const bytes = new Uint8Array(memory.buffer);
  const {chr}=splitDump(rom);
  bytes.set(chr,r.chr_rom.value);
  r.cpu_init(); r.video_init(r.chr_rom.value); r.render_init(); r.apu_init(48000); g.cpu_reset_entry();
  let time=0, carry=0;
  const draw=()=>{
    r.render_frame();
    const ptr=r.frame.value;
    for(let i=0;i<61440;i++){image.data[4*i]=bytes[ptr+3*i];image.data[4*i+1]=bytes[ptr+3*i+1];image.data[4*i+2]=bytes[ptr+3*i+2];image.data[4*i+3]=255;}
    ctx.putImageData(image,0,0);
  };
  const loop=ts=>{
    if(!running)return;
    carry=Math.min(carry+Math.max(0,ts-time),100);time=ts;
    while(carry>=1000/60){
      carry-=1000/60;
      let buttons=0;
      for(const key of pressed) buttons|=keys.get(key);
      for(const key of tapped) buttons|=keys.get(key);
      tapped.clear();
      const gp=navigator.getGamepads?.()[0];
      if(gp){
        const has=n=>gp.buttons[n]?.pressed;
        buttons|=(has(0)?1:0)|(has(2)?2:0)|(has(8)?4:0)|(has(9)?8:0)|(has(12)||gp.axes[1]<-.5?16:0)|(has(13)||gp.axes[1]>.5?32:0)|(has(14)||gp.axes[0]<-.5?64:0)|(has(15)||gp.axes[0]>.5?128:0);
      }
      r.update_controller1(buttons);
      r.next_frame();r.sound_end_frame();r.apu_render(r.apu_output.value,800);
      if(audio.state==='running'){
        const buffer=audio.createBuffer(1,800,48000);
        buffer.copyToChannel(new Float32Array(memory.buffer,r.apu_output.value,800),0);
        if(sampleAt<audio.currentTime)sampleAt=audio.currentTime+.035;
        const node=audio.createBufferSource();node.buffer=buffer;node.connect(audio.destination);node.start(sampleAt);sampleAt+=1/60;
      }
    }
    draw();requestAnimationFrame(loop);
  };
  status.textContent='Ready';button.disabled=false;
  button.addEventListener('click',async()=>{
    if(running)return;
    button.disabled=true;
    audio=new AudioContext({sampleRate:48000});
    try {
      await audio.resume();
      sampleAt=audio.currentTime+.035;running=true;time=performance.now();button.hidden=true;
      status.textContent='Playing';requestAnimationFrame(loop);
    } catch(error) {
      status.textContent='Could not start audio. Press Play to retry.';
      await audio.close().catch(()=>{});
      button.disabled=false;
      console.error(error);
    }
  });
})().catch(e=>{status.textContent=e.message;console.error(e);});

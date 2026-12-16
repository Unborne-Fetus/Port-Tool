const button=document.querySelector('button'), state=document.querySelector('#state');
const canvas=document.querySelector('canvas'), ctx=canvas.getContext('2d');
const mapping={ArrowUp:1,ArrowDown:2,ArrowLeft:4,ArrowRight:8,KeyZ:16,KeyX:32,Enter:64};
let keys=0,running=false;
addEventListener('keydown',e=>{if(running&&mapping[e.code]){keys|=mapping[e.code];e.preventDefault()}});
addEventListener('keyup',e=>{if(mapping[e.code]){keys&=~mapping[e.code];e.preventDefault()}});
addEventListener('blur',()=>keys=0);
(async()=>{
 const f=await fetch('./game.wasm');if(!f.ok)throw Error('Missing static game build');
 const {instance}=await WebAssembly.instantiate(await f.arrayBuffer(),{});
 const e=instance.exports;
 e.sega8_init();
 const w=canvas.width=e.sega8_width(),h=canvas.height=e.sega8_height(),image=ctx.createImageData(w,h);
 let ts=0,todo=0,audio,nextAudio=0;
 const step=t=>{
   if(!running)return;
   todo=Math.min(80,todo+Math.max(0,t-ts));ts=t;
   while(todo>=1000/60){
     todo-=1000/60;
     const error=e.sega8_frame(keys);
     if(error){state.textContent='Static build stopped at unsupported hardware or code ('+error+').';running=false;return;}
     if(audio?.state==='running'){
       const buf=audio.createBuffer(1,800,48000);
       buf.copyToChannel(new Float32Array(e.memory.buffer,e.sega8_audio(),800),0);
       const src=audio.createBufferSource();src.buffer=buf;src.connect(audio.destination);
       if(nextAudio<audio.currentTime)nextAudio=audio.currentTime+.028;
       src.start(nextAudio);nextAudio+=1/60;
     }
   }
   image.data.set(new Uint8ClampedArray(e.memory.buffer,e.sega8_pixels(),w*h*4));ctx.putImageData(image,0,0);
   requestAnimationFrame(step);
 };
 button.disabled=false; state.textContent='Ready';
 button.onclick=async()=>{
   button.disabled=true;
   try{audio=new AudioContext({sampleRate:48000});await audio.resume()}catch{audio=null}
   running=true;ts=performance.now();state.textContent='Playing';button.hidden=true;requestAnimationFrame(step);
 };
})().catch(e=>{state.textContent=e.message;});

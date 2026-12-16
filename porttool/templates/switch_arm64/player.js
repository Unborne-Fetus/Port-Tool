'use strict';
(() => {
  const $ = id => document.getElementById(id);
  const canvas = $('screen'), context = canvas.getContext('2d', {alpha:false});
  const keys = new Map(Object.entries({ArrowLeft:12,KeyA:12,ArrowUp:13,KeyW:13,ArrowRight:14,KeyD:14,ArrowDown:15,KeyS:15,KeyZ:0,KeyX:1,KeyC:2,KeyV:3,Enter:10,Space:11}));
  const pressed = new Set();
  let game, running=false, frame, last=0, pendingSync=Promise.resolve();
  let storageReady=false,stoppedError='';
  const sync = populate => new Promise((resolve,reject) => game.FS.syncfs(populate,error=>error?reject(error):resolve()));
  const persist = () => pendingSync = pendingSync.catch(()=>{}).then(()=>sync(false));
  const status = text => $('status').textContent=text;
  function updateKey(bit) {
    if(game) game._a64_web_key(bit, [...pressed].some(code=>keys.get(code)===bit || code===`touch-${bit}`)?1:0);
  }
  function render() {
    const width=game._a64_web_width(),height=game._a64_web_height(),pointer=game._a64_web_pixels();
    if(!width||!height||!pointer)return;
    if(!frame||frame.width!==width||frame.height!==height){canvas.width=width;canvas.height=height;frame=context.createImageData(width,height);}
    frame.data.set(game.HEAPU8.subarray(pointer,pointer+width*height*4));context.putImageData(frame,0,0);
  }
  function tick(now) {
    if(!running)return;
    if(now-last>=1000/60-1){last=now;try{running=!!game._a64_web_tick();if(game._a64_web_failed())stoppedError=game.ccall('a64_web_error','string',[],[]);render();}catch(error){running=false;stoppedError=error.message;}}
    if(running)requestAnimationFrame(tick);
    else { $('save').disabled=true;persist().then(()=>status(stoppedError?`Game stopped: ${stoppedError}`:'Game exited. Local game saves were preserved. Restart to play again.')).catch(()=>status(stoppedError?`Game stopped: ${stoppedError}`:'Game exited. Browser storage could not be saved.')); }
  }
  $('start').addEventListener('click',async()=>{
    $('start').disabled=true;status('Loading the local game build…');
    try {
      game=await PortToolGame({noInitialRun:true,printErr:message=>console.error(message)});
      const namespace=window.PORTTOOL_BUILD_ID;
      if(!/^[a-f0-9]{64}$/.test(namespace))throw Error('Invalid local build identifier');
      const mount='/store-'+namespace;game.FS.mkdir(mount);game.FS.mount(game.FS.filesystems.IDBFS,{},mount);game.FS.symlink(mount,'/local');
      try {await sync(true);storageReady=true;}catch {status('Browser storage is unavailable. This session can still play.');}
      const Audio=window.AudioContext||window.webkitAudioContext;
      if(Audio){try{game.portToolAudio=new Audio();game.portToolAudio.resume().catch(()=>{});}catch{}}
      if(!game._a64_web_start())throw Error('Runtime initialization failed');
      running=true;$('save').disabled=false;$('load').disabled=false;canvas.focus();
      status(storageReady?'Playing. Saves remain in this browser.':'Playing. Persistent browser storage is unavailable.');
      requestAnimationFrame(tick);
    }catch(error){status(`Could not start: ${error.message}`);$('start').disabled=false;}
  });
  $('save').addEventListener('click',async()=>{
    try{if(!game._a64_web_save())throw Error('This frame cannot be saved');await persist();status('Saved this build’s gameplay state in this browser.');}
    catch(error){status(`Save failed: ${error.message}`);}
  });
  $('load').addEventListener('click',()=>{
    if(!game._a64_web_load()){status('No compatible saved state is available for this build.');return;}
    if(!running){running=true;requestAnimationFrame(tick);}$('save').disabled=false;render();status('Loaded local gameplay state.');canvas.focus();
  });
  $('restart').addEventListener('click',()=>location.reload());
  addEventListener('keydown',event=>{if(!keys.has(event.code)||!running)return;event.preventDefault();pressed.add(event.code);updateKey(keys.get(event.code));});
  addEventListener('keyup',event=>{if(!keys.has(event.code))return;event.preventDefault();pressed.delete(event.code);updateKey(keys.get(event.code));});
  addEventListener('blur',()=>{pressed.clear();if(game)for(const bit of new Set(keys.values()))game._a64_web_key(bit,0);});
  for(const button of document.querySelectorAll('[data-bit]')){
    const bit=Number(button.dataset.bit),key=`touch-${bit}`;
    button.addEventListener('pointerdown',event=>{event.preventDefault();button.setPointerCapture(event.pointerId);pressed.add(key);updateKey(bit);});
    for(const name of ['pointerup','pointercancel','lostpointercapture'])button.addEventListener(name,()=>{pressed.delete(key);updateKey(bit);});
  }
  // Local diagnostics for QA; no network, chat control, or file upload API.
  window.portToolPlayer={get running(){return running;},get module(){return game;},get storageReady(){return storageReady;}};
})();

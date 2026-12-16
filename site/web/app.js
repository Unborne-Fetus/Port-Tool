import {zipFiles} from './handoff.mjs';
import {validateExchange,wrapHandoff,chatFiles,selectedFiles,makeReturn} from './exchange.mjs';
const $=id=>document.getElementById(id);let exchange=null,files=null;
function message(text,error=false){$('message').textContent=text;$('message').classList.toggle('error',error);$('message').hidden=!text;}
function save(content,name,type='text/plain'){const url=URL.createObjectURL(new Blob([content],{type}));const a=document.createElement('a');a.href=url;a.download=name;a.click();setTimeout(()=>URL.revokeObjectURL(url),2000);}
function refresh(){files=chatFiles(exchange,$('extraNote').value);const selected=$('previewSelect').value;$('previewSelect').replaceChildren(...Object.keys(files).map(name=>{const o=document.createElement('option');o.value=o.textContent=name;return o;}));if(selected in files)$('previewSelect').value=selected;$('filePreview').textContent=files[$('previewSelect').value];$('fileList').replaceChildren(...Object.entries(files).map(([name,contents])=>{const b=document.createElement('button');b.className='file';b.textContent=name;b.onclick=()=>save(contents,name.split('/').at(-1),name.endsWith('.json')?'application/json':'text/plain');return b;}));}
$('importButton').onclick=()=>$('packetFile').click();
$('packetFile').onchange=async()=>{const f=$('packetFile').files[0];if(!f)return;try{
 if(f.size>5*1024*1024)throw Error('Choose an exchange packet up to 5 MiB. ROMs, saves and credentials stay local.');
 const value=JSON.parse(await f.text()),candidate=value.schema==='porttool.handoff/1'?await wrapHandoff(value):await validateExchange(value);
 if(candidate.direction!=='to-site')throw Error('This packet is a return for the local review inbox. Import an outgoing exchange from the desktop tool here.');
 exchange=candidate;
 const p=exchange.handoff;$('projectName').textContent=p.project.name;$('architecture').textContent=p.project.format+' / '+p.project.architecture;$('identity').textContent=p.project.id+' · SHA-256 '+p.project.source_sha256;$('issueTitle').textContent=p.known_issue.title;$('observed').textContent=p.known_issue.observed;$('expected').textContent=p.known_issue.expected;$('buildStatus').textContent=JSON.stringify(p.build_status,null,2);$('fileName').textContent=f.name+' · '+exchange.messages.length+' messages · '+exchange.files.length+' selected files';$('workspace').hidden=false;refresh();message('Exchange ready. Review the chat files, then prepare a return message or patch packet below.');
 }catch(e){message(e.message,true);}finally{$('packetFile').value='';}};
$('extraNote').oninput=()=>{if(exchange)refresh();};$('previewSelect').onchange=()=>{$('filePreview').textContent=files[$('previewSelect').value];};
$('copyPrompt').onclick=async()=>{if(!files)return;try{await navigator.clipboard.writeText(files['START_HERE.md']);message('Fresh-chat prompt copied. Attach the accompanying evidence and selected source files.');}catch{save(files['START_HERE.md'],'START_HERE.md','text/markdown');message('Clipboard access is unavailable. START_HERE.md was downloaded instead.');}};
$('downloadAll').onclick=()=>{if(files){save(zipFiles(files),'Port-Tool-Chat-Handoff.zip','application/zip');message('Chat bundle downloaded. It contains the evidence and text files you selected.');}};
$('replyFiles').onchange=()=>{$('replyFileList').textContent=[...$('replyFiles').files].map(f=>f.name+' ('+f.size+' bytes)').join(', ')||'No return files selected.';};
$('replyForm').onsubmit=async e=>{e.preventDefault();if(!exchange)return;try{
 const text=$('replyMessage').value.trim(),messages=text?[{author:$('replyAuthor').value,text}]:[];
 const reply=await makeReturn(exchange,messages,await selectedFiles($('replyFiles').files));
 save(JSON.stringify(reply,null,2),'return.porttool.json','application/json');message('Return packet downloaded. Import it into the local Review inbox. Patches remain review-only.');
 }catch(error){message(error.message,true);}};

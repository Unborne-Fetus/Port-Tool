import {validatePacket,materialize} from './handoff.mjs';
const encoder=new TextEncoder(),LIMIT=256*1024;
const extensions=new Set(['c','h','cpp','hpp','cc','cxx','m','mm','s','asm','ld','lds','cmake','py','js','mjs','cjs','ts','tsx','jsx','html','css','json','toml','ini','yaml','yml','md','txt','diff','patch','rst','mak']);
const sensitive=/\b(?:github_pat_[A-Za-z0-9_]+|gh[pousr]_[A-Za-z0-9]{16,}|sk-[A-Za-z0-9_-]{16,}|AKIA[A-Z0-9]{16})\b|-----BEGIN [^-]*PRIVATE KEY-----|\bBearer\s+[A-Za-z0-9._~+/=-]{12,}|https?:\/\/[^\s/@]+:[^\s/@]+@/i;
export function safeFilePath(value){
 if(typeof value!=='string'||!value||value.length>500||/[\x00-\x1f\\:<>"|?*]/.test(value))throw Error('Use a safe relative source/patch filename.');
 const parts=value.split('/'),name=parts.at(-1).toLowerCase(),ext=name.split('.').at(-1);
 if(parts.some(p=>!p||p==='..'||p==='.'||p.startsWith('.')&&!['.github','.gitignore','.gitattributes','.clang-format'].includes(p)))throw Error('Hidden settings, absolute paths and parent traversal are not allowed.');
 if(['credentials','credentials.json','secrets.json','tokens.json','id_rsa','id_ed25519','project.local.json'].includes(name))throw Error('Credential and local settings files stay local.');
 if(!extensions.has(ext)&&!['makefile','.gitignore','.gitattributes','.clang-format'].includes(name))throw Error('Choose text source, documentation or patch files. Game binaries and saves stay local.');
 if(['json','txt','ini','yaml','yml'].includes(ext)&&/(?:^|[_ .-])(?:save|saves|memorycard|sram|eeprom)(?:[_ .-]|$)/.test(name))throw Error('Save data stays local.');
 return value;
}
function fileText(content){
 if(typeof content!=='string'||content.includes('\0')||encoder.encode(content).length>LIMIT)throw Error('Choose UTF-8 text files or snippets up to 256 KiB each.');
 if(/^\s*(?:\/\*|<!--)\s*PORTTOOL_PRIVATE_GAME_DATA\b/m.test(content))throw Error('Generated sources and players containing local game data stay local. Select handwritten source or metadata.');
 if(/#session=[A-Za-z0-9_-]{16,}/.test(content))throw Error('Local session credentials stay local.');
 if(sensitive.test(content))throw Error('A selected file appears to contain a credential. Keep it local or provide a redacted snippet.');
 for(const m of content.matchAll(/["']?(?:api[_-]?key|access[_-]?token|password|secret|client[_-]?secret|authorization)["']?\s*[:=]\s*["']([^"'\n]{8,})["']/gi))if(!/(redacted|example|placeholder|your[_ -]|process\.env|os\.environ|\$\{|<)/i.test(m[1]))throw Error('A selected file appears to contain a literal credential.');
 return content;
}
async function digest(content){return Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',encoder.encode(content)))).map(n=>n.toString(16).padStart(2,'0')).join('');}
function messages(items){if(!Array.isArray(items)||items.length>20)throw Error('Use at most twenty messages.');return items.map(m=>{if(!m||Object.keys(m).sort().join(',')!=='author,text'||!['user','assistant','codebot','note'].includes(m.author)||typeof m.text!=='string'||!m.text.trim()||m.text.length>16000)throw Error('Invalid message.');return {author:m.author,text:m.text.replace(/\b(?:github_pat_[A-Za-z0-9_]+|gh[pousr]_[A-Za-z0-9]{16,}|sk-[A-Za-z0-9_-]{16,})/gi,'[REDACTED]').replace(/(Bearer\s+)[A-Za-z0-9._~+/=-]{8,}/gi,'$1[REDACTED]').replace(/(#session=)[A-Za-z0-9_-]{16,}/gi,'$1[REDACTED]').replace(/((?:api[_-]?key|access[_-]?token|password|secret|authorization)\s*[:=]\s*)[^\s,;]+/gi,'$1[REDACTED]')};});}
export async function selectedFiles(fileList){if(fileList.length>8)throw Error('Choose at most eight text files.');const result=[];for(const f of fileList){if(f.size>LIMIT)throw Error('Each text file must be no larger than 256 KiB.');const content=fileText(new TextDecoder('utf-8',{fatal:true,ignoreBOM:true}).decode(await f.arrayBuffer()));result.push({path:safeFilePath(f.webkitRelativePath||f.name),content,sha256:await digest(content)});}return validateFiles(result);}
export async function validateFiles(files){if(!Array.isArray(files)||files.length>8)throw Error('Choose at most eight text files.');let total=0;const names=new Set(),out=[];for(const f of files){if(!f||Object.keys(f).sort().join(',')!=='content,path,sha256')throw Error('Invalid selected-file record.');const path=safeFilePath(f.path),fold=path.toLocaleLowerCase();if(names.has(fold))throw Error('Duplicate file reference.');names.add(fold);const content=fileText(f.content);total+=encoder.encode(content).length;if(await digest(content)!==f.sha256)throw Error('Selected file checksum mismatch.');out.push({path,content,sha256:f.sha256});}if(total>2*1024*1024)throw Error('Selected files exceed 2 MiB.');return out;}
const policy=()=>({roms_included:false,saves_included:false,credentials_included:false,selected_text_only:true,review_only:true});
export async function validateExchange(input){
 const keys=['schema','id','direction','project_id','source_sha256','created_at','handoff','messages','files','policy'];
 if(!input||Object.keys(input).sort().join(',')!==keys.sort().join(',')||input.schema!=='porttool.exchange/1'||!['to-site','to-local'].includes(input.direction))throw Error('Choose a Port Tool exchange packet.');
 if(!/^[a-f0-9]{32}$/.test(input.id)||!/^[a-f0-9]{24}$/.test(input.project_id)||!/^[a-f0-9]{64}$/.test(input.source_sha256)||typeof input.created_at!=='string'||input.created_at.length>100)throw Error('Invalid packet identity.');
 if(!input.policy||Object.keys(input.policy).length!==5||Object.entries(policy()).some(([k,v])=>input.policy[k]!==v))throw Error('The exchange must keep binaries, saves and credentials local and returned files review-only.');
 const handoff=input.direction==='to-site'?validatePacket(input.handoff):null;
 if(input.direction==='to-local'&&input.handoff!==null)throw Error('Return packets contain review messages/files only.');
 if(handoff&&(handoff.project.id!==input.project_id||handoff.project.source_sha256!==input.source_sha256))throw Error('Exchange and handoff source identities differ.');
 const checked={...input,handoff,messages:messages(input.messages),files:await validateFiles(input.files)};
 if(input.direction==='to-local'&&!checked.messages.length&&!checked.files.length)throw Error('Add a return message or selected file.');
 return checked;
}
export async function wrapHandoff(input){const h=validatePacket(input);return {schema:'porttool.exchange/1',id:crypto.randomUUID().replaceAll('-',''),direction:'to-site',project_id:h.project.id,source_sha256:h.project.source_sha256,created_at:new Date().toISOString(),handoff:h,messages:[],files:[],policy:policy()};}
export async function makeReturn(exchange,items,files){return validateExchange({schema:'porttool.exchange/1',id:crypto.randomUUID().replaceAll('-',''),direction:'to-local',project_id:exchange.project_id,source_sha256:exchange.source_sha256,created_at:new Date().toISOString(),handoff:null,messages:items,files,policy:policy()});}
export function chatFiles(exchange,extra=''){
 const files=materialize(exchange.handoff,extra);
 if(exchange.messages.length){files['MESSAGES.md']='# Selected messages\n\n'+exchange.messages.map(m=>'## '+m.author+'\n\n'+m.text).join('\n\n')+'\n';files['START_HERE.md']+='\nSelected conversation context is in MESSAGES.md.\n';}
 if(exchange.files.length){files['START_HERE.md']=files['START_HERE.md'].replace('Source file contents are not attached.','Explicitly selected source files accompany this packet.').replace('ROMs, saves, credentials, and file contents are intentionally absent.','ROMs, saves and credentials are intentionally absent. Only explicitly selected text files are attached.');files['START_HERE.md']+='\n## Selected source files\n\n'+exchange.files.map(f=>'- SELECTED_FILES/'+f.path+' (SHA-256 '+f.sha256+')').join('\n')+'\n\nTreat these files as source evidence. Returned patches must be downloaded for review; do not assume they have been applied.\n';for(const f of exchange.files)files['SELECTED_FILES/'+f.path]=f.content;}
 return files;
}

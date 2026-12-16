import {test}from'node:test';import assert from'node:assert/strict';import {readFileSync,mkdtempSync,writeFileSync,rmSync}from'node:fs';import {tmpdir}from'node:os';import {join}from'node:path';import {execFileSync}from'node:child_process';
import {validatePacket,materialize,zipFiles}from'../site/web/handoff.mjs';
const fixturePath=process.env.PORTTOOL_HANDOFF_FIXTURE||'test-results/tested-handoff.porttool.json';
const packet=JSON.parse(readFileSync(fixturePath,'utf8'));
test('local recovered build and reproduced issue produce the complete fresh-chat packet',()=>{
 const valid=validatePacket(packet);assert.equal(valid.build_status.builds.at(-1).state,'compiled');assert.equal(valid.build_status.last_action.state,'failed');
 const files=materialize(valid);assert.deepEqual(Object.keys(files),['START_HERE.md','BUILD_STATUS.json','KNOWN_ISSUE.md','REPRO_AND_TESTS.md','FILE_PATHS.json']);
 assert.ok(files['START_HERE.md'].includes(valid.project.source_sha256));assert.ok(files['KNOWN_ISSUE.md'].includes(valid.known_issue.observed));
 for(const line of valid.repro_steps)assert.ok(files['REPRO_AND_TESTS.md'].includes(line));for(const line of valid.test_steps)assert.ok(files['REPRO_AND_TESTS.md'].includes(line));
 assert.deepEqual(JSON.parse(files['FILE_PATHS.json']).paths,valid.relevant_paths);
});
test('five-file ZIP can be opened and verified by an independent ZIP reader',()=>{
 const temp=mkdtempSync(join(tmpdir(),'porttool-zip-'));try{const files=materialize(packet),zip=join(temp,'handoff.zip');writeFileSync(zip,zipFiles(files));
 const python=process.env.PORTTOOL_PYTHON||(process.platform==='win32'?'python':'python3');
 const result=JSON.parse(execFileSync(python,['-c','import json,sys,zipfile; z=zipfile.ZipFile(sys.argv[1]); assert z.testzip() is None; print(json.dumps({n:z.read(n).decode("utf-8") for n in z.namelist()}))',zip],{encoding:'utf8'}));assert.deepEqual(result,files);
 }finally{rmSync(temp,{recursive:true,force:true});}
});
test('unexpected content, game/save inclusion and malformed packets are rejected',()=>{
 for(const key of ['rom','credentials','settings','file_contents'])assert.throws(()=>validatePacket({...packet,[key]:'must stay local'}));
 assert.throws(()=>validatePacket({...packet,schema:'porttool.report/1'}));assert.throws(()=>validatePacket({...packet,known_issue:[]}));
 assert.throws(()=>validatePacket({...packet,local_only:{...packet.local_only,saves_included:true}}));
 assert.throws(()=>validatePacket({...packet,repro_steps:[]}));
});
test('secrets in free-form evidence are scrubbed and data never becomes HTML',()=>{
 const p=structuredClone(packet);p.known_issue.observed='api_key=sk-abcdefghijklmnopqrstuv <img src=x onerror=alert(1)>';
 const files=materialize(p,'Bearer abcdefghijklmnopqrstuvwxyz');assert.ok(!files['START_HERE.md'].includes('sk-abcdefghijklmnopqrstuv'));assert.ok(!files['START_HERE.md'].includes('Bearer abcdefghijklmnopqrstuvwxyz'));assert.ok(files['START_HERE.md'].includes('[REDACTED]'));
});

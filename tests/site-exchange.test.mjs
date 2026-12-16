import {test}from'node:test';import assert from'node:assert/strict';import {readFileSync,writeFileSync}from'node:fs';import {validateExchange,makeReturn,chatFiles,validateFiles}from'../site/web/exchange.mjs';
const fixture=process.env.PORTTOOL_EXCHANGE_FIXTURE||'test-results/tested-exchange.porttool.json';
const exchange=JSON.parse(readFileSync(fixture,'utf8'));
test('actual local export reaches Site with messages and exact selected source contents',async()=>{
 const checked=await validateExchange(exchange),files=chatFiles(checked);
 assert.equal(checked.direction,'to-site');assert.ok(files['MESSAGES.md'].includes(checked.messages[0].text));
 assert.equal(files['SELECTED_FILES/'+checked.files[0].path],checked.files[0].content);
 assert.ok(files['START_HERE.md'].includes(checked.files[0].sha256));
});
test('Site returns a project-bound message and patch for local review only',async()=>{
 const content='--- a/native/sample.c\n+++ b/native/sample.c\n@@ -1 +1 @@\n-old\n+review_this_change\n';
 const sha256=Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',new TextEncoder().encode(content)))).map(n=>n.toString(16).padStart(2,'0')).join('');
 const reply=await makeReturn(exchange,[{author:'codebot',text:'Proposed patch only. Review it and run the exact tests before any separate application.'}],[{path:'proposal.patch',content,sha256}]);
 assert.equal(reply.direction,'to-local');assert.equal(reply.policy.review_only,true);assert.equal(reply.handoff,null);assert.equal(reply.project_id,exchange.project_id);
 writeFileSync(process.env.PORTTOOL_RETURN_OUTPUT||'test-results/returned.exchange.porttool.json',JSON.stringify(reply,null,2));
});
test('credentials, binary types, traversal and checksum mismatches cannot enter selected files',async()=>{
 for(const path of ['game.z64','save.json','.env','../source.c','credentials.json'])await assert.rejects(validateFiles([{path,content:'text',sha256:'0'.repeat(64)}]));
 await assert.rejects(validateFiles([{path:'source.c',content:'Bearer abcdefghijklmnopqrstuvwxyz',sha256:'0'.repeat(64)}]));
 const bad=structuredClone(exchange);bad.files[0].content+='changed';await assert.rejects(validateExchange(bad));
});
test('generated C and HTML containing embedded local game data cannot be exchanged',async()=>{
 for(const content of ['/* PORTTOOL_PRIVATE_GAME_DATA */\nunsigned char image[]={1,2};','<!-- PORTTOOL_PRIVATE_GAME_DATA -->\n<html>']){
  const sha256=Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',new TextEncoder().encode(content)))).map(n=>n.toString(16).padStart(2,'0')).join('');
  await assert.rejects(validateFiles([{path:'generated.c',content,sha256}]),/stay local/);
 }
});

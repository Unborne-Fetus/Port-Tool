import fs from 'node:fs';
import path from 'node:path';
import {pathToFileURL} from 'node:url';

const [dir,cart,out] = process.argv.slice(2);
const load = name => fs.readFileSync(path.join(dir,name));
const loadText = name => load(name).toString('utf8');
const {link,runtimeLayout} = await import(pathToFileURL(path.join(dir,'web/link.js')));
const compiler = await import(pathToFileURL(path.join(dir,'porttool-recompiler.mjs')));
const {runtime} = await link(load('porttool-runtime.wasm'),null,null);
const layout = Object.entries(runtimeLayout(runtime)).map(([n,a])=>n+" "+a).join("\n");
const error = compiler.recompile(new Uint8Array(fs.readFileSync(cart)),loadText('porttool-selected.map'),
    loadText('porttool-native-routines.txt'),layout,stage=>console.log('Static recovery: '+stage));
if (error || compiler.warning()) throw Error(error || compiler.warning());
const expected = new Set(['constants.h','data.h','data.c','code.h','code.c','vars.h']);
for (let i=0;i<compiler.file_count();i++){
  const name=compiler.file_name(i);
  if (!expected.delete(name)) throw Error('Unexpected generated filename: '+name);
  fs.writeFileSync(path.join(out,name),compiler.file_contents(i),{flag:'wx'});
}
if (expected.size) throw Error('Static compiler did not emit all expected files');
fs.writeFileSync(path.join(out,'game.wasm'),compiler.wasm().slice(),{flag:'wx'});

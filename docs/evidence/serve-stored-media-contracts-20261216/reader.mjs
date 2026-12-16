import fs from 'node:fs';
import assert from 'node:assert/strict';
import {pathToFileURL} from 'node:url';
const client=await import(pathToFileURL(process.argv[2]+'/tools/examples/js/chat_client.mjs'));
const rows=JSON.parse(fs.readFileSync(new URL('cases.json',import.meta.url)));
const out={};
for(const [key,row] of Object.entries(rows)) {
  const copy=structuredClone(row.pages);
  try{
    assert.deepEqual(client.restoreStoredMessages('media',copy),row.messages);
    out[key]=true;
  }catch(e){if(!(e instanceof client.ProtocolError))throw e;out[key]=false;}
  assert.deepEqual(copy,row.pages);
}
console.log(JSON.stringify(out));

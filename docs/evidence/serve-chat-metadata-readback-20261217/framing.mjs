import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {resolve} from 'node:path';
import {pathToFileURL} from 'node:url';
const {ChatClient,ProtocolError}=await import(pathToFileURL(resolve(process.argv[2],'tools/examples/js/chat_client.mjs')));
const {default: OpenAI}=await import(pathToFileURL(resolve(process.argv[3],'index.mjs')));
const version=JSON.parse(readFileSync(resolve(process.argv[3],'package.json'))).version;
const results={};
for (const item of JSON.parse(readFileSync(0,'utf8'))) {
  const calls=[];
  const client=new ChatClient(OpenAI,{baseURL:'https://q4t.invalid/v1',apiKey:'fixture',fetchImpl:async(url, init)=>{
    assert.equal(new URL(url).origin,'https://q4t.invalid');
    calls.push(init.method);
    return new Response(item.wire,{status:200, headers:{'content-type':item.media,
      'content-length':String(Buffer.byteLength(item.wire)+item.delta)}});
  }});
  try {
    const answer=item.method==='GET'?await client.storedCompletion(item.input.request_id,item.input)
      :await client.chat(item.input);
    assert.equal(answer.id,item.input.request_id);
    assert.equal(answer.message.content.trim(),'42');
    results[item.name]='answer';
  } catch (error) {
    assert(error instanceof ProtocolError && error.message.includes('response length'),error);
    results[item.name]='length';
  }
  assert.deepEqual(calls,[item.method]);
}
console.log(JSON.stringify({['node-'+version]:results}));

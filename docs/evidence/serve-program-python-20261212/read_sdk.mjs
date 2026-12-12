import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { pathToFileURL } from 'node:url';
import { gunzipSync } from 'node:zlib';
const [modulePath, dir]=process.argv.slice(2);
const {default:OpenAI}=await import(pathToFileURL(resolve(modulePath,'index.mjs')));
const read=name=>gunzipSync(readFileSync(resolve(dir,name+'.wire.gz')));
const expected=JSON.parse(read('stored'));
const fetch=async input=>{
  const url=new URL(input.url ?? input);
  assert.equal(url.pathname,'/v1/responses/'+expected.id);
  const streaming=url.searchParams.get('stream')==='true';
  return new Response(read(streaming?'replay':'stored'),{headers:{'content-type':streaming?'text/event-stream':'application/json'}});
};
const sdk=new OpenAI({apiKey:'fixture',baseURL:'https://fixture.invalid/v1',fetch,maxRetries:0});
const include=['code_interpreter_call.outputs'];
const res=await sdk.responses.retrieve(expected.id,{include});
const child=res.output.find(i=>i.type==='code_interpreter_call');
const program=res.output.find(i=>i.type==='program');
const result=res.output.find(i=>i.type==='program_output');
assert.equal(result.call_id,program.call_id);
assert(!('caller' in child) && !('call_id' in child));
assert.equal(child.outputs[0].logs.trim(),result.result);
let frames=0, terminal=null;
for await (const e of await sdk.responses.retrieve(expected.id,{stream:true,include})) {
  assert.equal(e.sequence_number,frames++);
  if(e.type==='response.completed')terminal=e.response.id;
}
assert.equal(terminal,expected.id);
const version=JSON.parse(readFileSync(resolve(modulePath,'package.json'))).version;
console.log(JSON.stringify({version,id:res.id,child:child.id,container:child.container_id,answer:result.result,frames}));

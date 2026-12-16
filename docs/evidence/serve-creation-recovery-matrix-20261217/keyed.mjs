import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { pathToFileURL } from 'node:url';
import { createInterface } from 'node:readline';
const pkg=process.argv[2];
const {default:OpenAI}=await import(pathToFileURL(resolve(pkg,'index.mjs')));
const version=JSON.parse(readFileSync(resolve(pkg,'package.json'))).version;
const input=createInterface({input:process.stdin});
const lines=input[Symbol.asyncIterator]();
const read=async()=>JSON.parse((await lines.next()).value);
const {request:body,key}=await read();
const attempts=[];
const client=new OpenAI({apiKey:'fixture',baseURL:'https://q4t.invalid/v1',maxRetries:2,
  fetch:async (url,init)=>{
    assert(['https://q4t.invalid/v1/responses','https://q4t.invalid/v1/responses?beta=true'].includes(String(url)));
    assert.equal(init.method,'POST');
    assert.deepEqual(JSON.parse(init.body),body);
    const retry=new Headers(init.headers).get('x-stainless-retry-count');
    attempts.push(retry);
    console.log(JSON.stringify({key:new Headers(init.headers).get('idempotency-key'),retry,body:init.body,path:new URL(url).pathname + new URL(url).search}));
    const reply=await read();
    if(reply.lost) throw new TypeError('test transport suppressed first response');
    return new Response(reply.body,{headers:reply.headers,status:reply.status});
  }});
try {
  const stream=await client.responses.create(body,{headers:{'Idempotency-Key':key}});
  if(!body.stream){
    assert.equal(stream.status,'completed');
    assert.equal(stream.output_text.trim(),'42');
    console.log(JSON.stringify({sdk:'node-'+version,attempts,status:stream.status,id:stream.id,text:'42'}));
  } else {
  const events=[];
  for await (const event of stream) events.push(event);
  assert.equal(events.length,10);
  const first=events[0];
  const last=events.at(-1);
  assert.equal(first.type,'response.created');
  assert.equal(last.type,'response.completed');
  assert.equal(events.filter(e=>e.type==='response.completed').length,1);
  assert.equal(first.response.id,last.response.id);
  const text=events.filter(e=>e.type==='response.output_text.delta').map(e=>e.delta).join('').trim();
  assert.equal(text,'42');
  assert.equal(last.response.status,'completed');
  assert.deepEqual(attempts,['0','1']);
  console.log(JSON.stringify({sdk:'node-'+version,attempts,status:last.response.status,id:last.response.id,text}));
  }
} finally {
  input.close();
  process.stdin.unref();
}

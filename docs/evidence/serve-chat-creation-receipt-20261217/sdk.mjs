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
const body=await read();
const attempts=[];
const client=new OpenAI({apiKey:'fixture',baseURL:'https://q4t.invalid/v1',maxRetries:2,
  fetch:async (url,init)=>{
    assert(['https://q4t.invalid/v1/chat/completions'].includes(String(url)));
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
  const response=await client.chat.completions.create(body,{headers:{'Idempotency-Key':'receipt-node'}});
  let text,id,usage;
  if(body.stream) {
    const events=[];
    for await (const event of response) events.push(event);
    id=events[0].id;
    assert(events.every(e=>e.id===id));
    const choices=events.flatMap(e=>e.choices);
    assert.deepEqual(choices.map(c=>c.finish_reason).filter(Boolean),['stop']);
    text=choices.map(c=>c.delta.content||'').join('').trim();
    usage=events.at(-1).usage;
  } else {
    assert.equal(response.choices[0].finish_reason,'stop');
    text=response.choices[0].message.content.trim();
    id=response.id;
    usage=response.usage;
  }
  assert.equal(text,'42');
  assert(usage.completion_tokens>0);
  assert.deepEqual(attempts,['0','1']);
  console.log(JSON.stringify({sdk:'node-'+version,attempts,status:'completed',id,text}));
} finally {
  input.close();
  process.stdin.unref();
}

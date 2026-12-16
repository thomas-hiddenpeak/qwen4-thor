import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { pathToFileURL } from 'node:url';
import { createInterface } from 'node:readline';
const pkg=process.argv[2];
const {default:OpenAI, APIError}=await import(pathToFileURL(resolve(pkg,'index.mjs')));
const version=JSON.parse(readFileSync(resolve(pkg,'package.json'))).version;
const input=createInterface({input:process.stdin});
const lines=input[Symbol.asyncIterator]();
const read=async()=>JSON.parse((await lines.next()).value);
const body=await read();
const attempts=[];
const client=new OpenAI({apiKey:'fixture',baseURL:'https://q4t.invalid/v1',maxRetries:2,
  fetch:async (url,init)=>{
    assert.equal(String(url),'https://q4t.invalid/v1/chat/completions');
    assert.equal(init.method,'POST');
    assert.deepEqual(JSON.parse(init.body),body);
    const retry=new Headers(init.headers).get('x-stainless-retry-count');
    attempts.push(retry);
    console.log(JSON.stringify({retry,body:init.body}));
    const reply=await read();
    if(reply.lost) throw new TypeError('test transport suppressed first response');
    return new Response(reply.body,{headers:reply.headers,status:reply.status});
  }});
try {
  await assert.rejects(client.chat.completions.create(body),error=>{
    assert(error instanceof APIError);
    assert.equal(error.status,409);
    assert.equal(error.code,'stored_chat_outcome_unknown');
    assert.deepEqual(attempts,['0','1']);
    console.log(JSON.stringify({sdk:'node-'+version,attempts,status:error.status,code:error.code}));
    return true;
  });
} finally {
  input.close();
  process.stdin.unref();
}

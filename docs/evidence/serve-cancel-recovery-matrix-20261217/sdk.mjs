import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { pathToFileURL } from 'node:url';
import assert from 'node:assert/strict';
const load = (...path) => import(pathToFileURL(resolve(...path)));
const { default: OpenAI, APIError } = await load(process.argv[3], 'index.mjs');
const { retrieveStoredResponse } = await load(process.argv[2], 'tools/serve_responses/stream_client.mjs');
const version=JSON.parse(readFileSync(resolve(process.argv[3],'package.json'))).version;
const cases=[];
for(const c of JSON.parse(readFileSync(0,'utf8'))) {
  const sent=[];
  const client=new OpenAI({apiKey:'offline',baseURL:'https://q4t.invalid/v1',maxRetries:c.limit,
    fetch:async (target,init)=>{
      const url=new URL(target);
      const headers=new Headers(init.headers);
      assert.equal(url.host,'q4t.invalid');
      assert(['','?beta=true'].includes(url.search));
      const method=init.method;
      assert(['GET','POST'].includes(method));
      assert.equal(url.pathname,'/v1/responses/'+c.id+(method==='POST'?'/cancel':''));
      assert(!init.body && !headers.has('idempotency-key'));
      sent.push([method,headers.get('x-stainless-retry-count')]);
      const responseHeaders={'content-type':'application/json'};
      if(method==='POST' && c.header!==null)responseHeaders['x-should-retry']=c.header;
      return new Response(method==='POST'?c.raw:c.reply,{status:method==='POST'?503:200,headers:responseHeaders});
    }});
  await assert.rejects(client.responses.cancel(c.id),err=>
     err instanceof APIError && err.status===503 && err.code==='response_read_memory_exhausted');
  const answer=await retrieveStoredResponse(client,c.body,{responseId:c.id});
  assert.equal(answer.id,c.id);
  assert.equal(answer.status,c.outcome);
  cases.push({name:c.name,mode:'node',sent,outcome:answer.status});
}
console.log(JSON.stringify({sdk:'node-'+version,cases}));

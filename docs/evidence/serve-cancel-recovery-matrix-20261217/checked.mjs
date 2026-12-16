import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { pathToFileURL } from 'node:url';
import assert from 'node:assert/strict';
const load = (...path) => import(pathToFileURL(resolve(...path)));
const { default: OpenAI, APIError, APIConnectionError } = await load(process.argv[3], 'index.mjs');
const { cancelBackgroundResponse, ResponsePending, ResponseStreamProtocolError } =
  await load(process.argv[2], 'tools/serve_responses/stream_client.mjs');
const version=JSON.parse(readFileSync(resolve(process.argv[3],'package.json'))).version;
const cases=[];
for (const c of JSON.parse(readFileSync(0,'utf8'))) {
  const sent=[];
  const client=new OpenAI({apiKey:'offline',baseURL:'https://q4t.invalid/v1',maxRetries:2,
    fetch:async (target,init)=>{
      const url=new URL(target);
      const headers=new Headers(init.headers);
      assert.equal(url.host,'q4t.invalid');
      assert(['','?beta=true'].includes(url.search));
      assert.equal(init.method,'POST');
      assert.equal(url.pathname,'/v1/responses/'+c.id+'/cancel');
      assert(!init.body && !headers.has('idempotency-key'));
      const selector=!!headers.get('openai-beta')?.includes('responses_multi_agent=v1');
      sent.push([init.method,url.pathname,headers.get('x-stainless-retry-count'),selector]);
      assert.equal(sent.length,1);
      assert.equal(selector,c.selector);
      if (c.raw===null) throw new TypeError('dropped');
      const h={'content-type':'application/json'};
      if (c.header!==null) h['x-should-retry']=c.header;
      return new Response(c.raw,{status:c.status,headers:h});
    }});
  let outcome;
  try {
    const answer=await cancelBackgroundResponse(client,c.body,{responseId:c.id,multiAgent:c.selector});
    assert.equal(answer.id,c.id);
    assert.deepEqual(answer.output,JSON.parse(c.raw).output);
    outcome=answer.status;
  } catch (e) {
    if (e instanceof ResponsePending) {
      assert.equal(e.response_id,c.id);
      outcome=e.status;
    } else if (e instanceof ResponseStreamProtocolError) outcome='invalid';
    else if (e instanceof APIConnectionError && c.raw===null) outcome='lost';
    else if (e instanceof APIError) {
      assert.equal(e.code,JSON.parse(c.raw).error.code);
      outcome=e.status;
    } else throw e;
  }
  assert.equal(sent.length,1);
  assert.equal(outcome,c.expected,c.name);
  cases.push({name:c.name,mode:'node',sent,outcome});
}
console.log(JSON.stringify({sdk:'node-'+version,cases}));

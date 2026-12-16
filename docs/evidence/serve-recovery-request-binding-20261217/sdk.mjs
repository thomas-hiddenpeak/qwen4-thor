import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { pathToFileURL } from 'node:url';
import assert from 'node:assert/strict';
const load = (...names) => import(pathToFileURL(resolve(...names)));
const {default: OpenAI, APIError} = await load(process.argv[3], 'index.mjs');
const {recoverStoredResponse, ResponsePending, ResponseStreamProtocolError} =
  await load(process.argv[2], 'tools/serve_responses/stream_client.mjs');
const version=JSON.parse(readFileSync(resolve(process.argv[3], 'package.json'))).version;
const test=JSON.parse(readFileSync(0,'utf8'));
const cases=[];
for (const row of test.rows) {
  const requests=[];
  const client=new OpenAI({apiKey:'fixture',baseURL:'https://q4t.invalid/v1',maxRetries:2,
    fetch:async (url,init)=>{
      assert.equal(init.method,'POST');
      assert.equal(new URL(url).pathname,'/v1/responses');
      assert.deepEqual(JSON.parse(init.body),{...row.request,q4t_replay_only:true});
      const hdr=new Headers(init.headers);
      assert.equal(hdr.get('idempotency-key'),row.key);
      assert.equal(!!hdr.get('openai-beta')?.includes('responses_multi_agent=v1'),!!row.selector);
      requests.push([init.method,hdr.get('x-stainless-retry-count'),new URL(url).pathname]);
      assert.equal(requests.length,1);
      return new Response(row.raw,{status:row.status,headers:{
        'content-type':row.request.stream?'text/event-stream':'application/json'}});
    }});
  let outcome;
  try {
    const result=await recoverStoredResponse(client,row.request,{key:row.key,capabilities:test.capabilities,
      responseId:row.expected,multiAgent:row.selector});
    assert.equal(result.id,row.accepted_id ?? test.ids[row.request.stream?'sse':'background']);
    assert.equal(result.output[0].content[0].text.trim(),'42');
    outcome=result.status;
  } catch (e) {
    if (e instanceof ResponsePending) {
      assert.equal(e.response_id,test.ids.background);
      outcome=e.status;
    } else if (e instanceof ResponseStreamProtocolError) outcome='invalid';
    else if (e instanceof APIError) outcome=e.status;
    else throw e;
  }
  assert.equal(requests.length,1);
  assert.equal(outcome,row.outcome,row.name);
  cases.push({name:row.name,asynchronous:true,requests,outcome});
}
console.log(JSON.stringify({sdk:'node-'+version,cases}));

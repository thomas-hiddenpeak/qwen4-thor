import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { pathToFileURL } from 'node:url';
import assert from 'node:assert/strict';
const load = (...names) => import(pathToFileURL(resolve(...names)));
const { default: OpenAI, APIError } = await load(process.argv[3], 'index.mjs');
const { retrieveStoredResponse, ResponsePending, ResponseStreamProtocolError } =
  await load(process.argv[2], 'tools/serve_responses/stream_client.mjs');
const version = JSON.parse(readFileSync(resolve(process.argv[3], 'package.json'))).version;
const cases = [];
for (const row of JSON.parse(readFileSync(0,'utf8'))) {
  const attempts = [];
  const client = new OpenAI({apiKey: 'fixture', baseURL: 'https://q4t.invalid/v1', maxRetries: 2,
    fetch: async (target, init) => {
      const url = new URL(target);
      const headers = new Headers(init.headers);
      assert.equal(init.method, 'GET');
      assert(!init.body && !headers.has('idempotency-key'));
      assert.equal(url.pathname,'/v1/responses/'+row.id);
      assert.equal(url.host,'q4t.invalid');
      assert.equal(headers.get('x-stainless-retry-count'),'0');
      assert.equal(!!headers.get('openai-beta')?.includes('responses_multi_agent=v1'),row.selector);
      const selectors = [];
      for (const [name,value] of url.searchParams.entries()) {
        if (name==='beta' && value==='true') continue;
        assert(['include','include[]'].includes(name));
        selectors.push(value);
      }
      assert.deepEqual(selectors,row.include);
      attempts.push({method:init.method,path:url.pathname,query:url.search.slice(1),
                     retry:headers.get('x-stainless-retry-count'),selector:row.selector});
      assert.equal(attempts.length,1);
      return new Response(row.raw,{status:row.status,headers:{'content-type':'application/json'}});
    }});
  let outcome;
  try {
    const result = await retrieveStoredResponse(client,row.body,{
      responseId:row.id,multiAgent:row.selector,retrievalInclude:row.include});
    assert.equal(result.id,row.id);
    assert.deepEqual(result.output, JSON.parse(row.raw).output);
    outcome = result.status;
  } catch (error) {
    if (error instanceof ResponsePending) {
      assert.equal(error.response_id,row.id);
      outcome = error.status;
    } else if (error instanceof ResponseStreamProtocolError) outcome = 'invalid';
    else if (error instanceof APIError) outcome = error.status;
    else throw error;
  }
  assert.equal(outcome,row.outcome,row.name);
  assert.equal(attempts.length,1);
  cases.push({name:row.name,mode:'node',attempts,outcome});
}
console.log(JSON.stringify({sdk:'node-'+version,cases}));

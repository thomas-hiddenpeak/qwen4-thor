import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {resolve} from 'node:path';
import {pathToFileURL} from 'node:url';
import {readBatchSnapshot} from '../../../tools/serve_responses/write_client.mjs';
import {indexBatchResults} from '../../../tools/serve_responses/batch_results.mjs';

const pkg = process.argv[2];
const {default: OpenAI} = await import(pathToFileURL(resolve(pkg,'index.mjs')));
const {version} = JSON.parse(readFileSync(resolve(pkg,'package.json')));
const scenarios = JSON.parse(readFileSync(0,'utf8'));
const sent = [], output = {};
let row;
const client = new OpenAI({apiKey:'fixture',baseURL:'https://q4t.invalid/snapshot/v1',
  maxRetries:2,fetchOptions:{redirect:'follow'},fetch:async (url, init) => {
    const response = row.replies[sent.length], h = new Headers(init.headers);
    sent.push([init.method,String(url),init.redirect,h.get('x-stainless-retry-count'),
      h.get('idempotency-key'),init.body == null]);
    if (response.code === 'lost') throw new Error('lost');
    return new Response(response.raw,{status:response.code,headers:{'content-type':'application/json',
      'location':'/other','x-should-retry':'true',...response.headers}});
  }});
for (const [name,test] of Object.entries(scenarios)) {
  row = test;
  sent.length = 0;
  const request = structuredClone(row.request);
  let outcome, value;
  try {
    value = await readBatchSnapshot(client,request,{batchId:row.batch_id,signal:new AbortController().signal});
    outcome = 'accept';
  } catch (error) {
    if (error instanceof OpenAI.APIConnectionError) outcome = 'lost';
    else if (error instanceof OpenAI.APIError) {
      assert.equal(error.error?.code,'controlled_error');
      outcome = String(error.status);
    } else if (error instanceof TypeError) outcome = 'reject';
    else throw error;
  }
  assert.deepEqual(request,row.request);
  assert.equal(client.maxRetries,2);
  assert.equal(client.fetchOptions.redirect,'follow');
  assert.deepEqual(sent,row.targets.map(path=>['GET','https://q4t.invalid'+path,'error','0',null,true]),name);
  assert.equal(outcome,row.expected,name);
  assert.deepEqual(value,row.value);
  const observed = {outcome,paths:sent.map(v=>new URL(v[1]).pathname)};
  if (value && row.index) {
    const files = value.files.map(file=>({file,chunks:Buffer.from(row.chunks[file.id],'base64')}));
    observed.index = await indexBatchResults(value.batch,{request,batchId:row.batch_id,
      inputBytes:Buffer.from(row.input,'base64'),files});
  }
  output[name] = observed;
}
console.log(JSON.stringify({version,async_:output}));

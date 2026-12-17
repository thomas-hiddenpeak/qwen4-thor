import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { pathToFileURL } from 'node:url';
const [root, pkg] = process.argv.slice(2);
const { default: OpenAI, APIError } = await import(pathToFileURL(resolve(pkg, 'index.mjs')));
const { recoverStoredWrite } = await import(pathToFileURL(resolve(root, 'tools/serve_responses/stream_client.mjs')));
const version = JSON.parse(readFileSync(resolve(pkg, 'package.json'))).version;
const { rows, capabilities } = JSON.parse(readFileSync(0, 'utf8'));
const results = [], sent = [];
let row;
const sdk = new OpenAI({apiKey:'fixture', maxRetries:2, baseURL:'https://q4t.invalid/gateway/v1',
  fetch:async (url, options) => {
    assert.equal(url,'https://q4t.invalid/gateway'+row.target);
    assert.equal(options.method,'POST');
    const headers = new Headers(options.headers);
    assert.equal(headers.get('x-stainless-retry-count'),'0');
    assert.equal(headers.get('idempotency-key'),'probe');
    assert.deepEqual(JSON.parse(options.body),{...row.request,q4t_replay_only:true});
    sent.push('0');
    return Response.json(row.reply, {status:row.status});
  }});
for (row of rows) {
  sent.length=0;
  let status=200, param=null;
  try {
    const reply=await recoverStoredWrite(sdk,row.target,row.request,{key:'probe',capabilities});
    assert.deepEqual(reply,row.reply);
  } catch (error) {
    if (!(error instanceof APIError)) throw error;
    assert.equal(error.code,'invalid_request');
    status=error.status;
    param=error.param;
  }
  assert.deepEqual([status,param,sent],[row.status,row.param,['0']]);
  results.push([row.name,'async',status,param,[...sent]]);
}
console.log(JSON.stringify({['node-'+version]:results}));

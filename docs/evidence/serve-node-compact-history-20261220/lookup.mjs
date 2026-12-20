import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { pathToFileURL } from 'node:url';
const [root, pkg] = process.argv.slice(2);
const { default: OpenAI } = await import(pathToFileURL(resolve(pkg, 'index.mjs')));
const { recoverStoredWrite, ResponseStreamProtocolError } = await import(pathToFileURL(resolve(root, 'tools/serve_responses/stream_client.mjs')));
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
    if (row.raw) return new Response(row.raw, {headers:{'content-type':'application/json'}});
    return Response.json(row.reply, {status:200});
  }});
for (row of rows) {
  sent.length=0;
  let accepted=true;
  try {
    const reply=await recoverStoredWrite(sdk,row.target,row.request,{key:'probe',capabilities});
    assert.deepEqual(reply,row.reply);
  } catch (error) {
    if (!(error instanceof ResponseStreamProtocolError)) throw error;
    accepted=false;
  }
  assert.deepEqual(sent,['0']);
  results.push([row.name,'async',accepted,[...sent]]);
}
console.log(JSON.stringify({['node-'+version]:results}));

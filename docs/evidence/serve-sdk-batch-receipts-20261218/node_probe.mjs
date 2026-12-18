import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {resolve} from 'node:path';
import {pathToFileURL} from 'node:url';
const [root, variant, pkg] = process.argv.slice(2);
const {default: OpenAI} = await import(pathToFileURL(resolve(pkg,'index.mjs')));
const {version} = JSON.parse(readFileSync(resolve(pkg,'package.json')));
const helper = await import(pathToFileURL(resolve(root,'write_client.mjs')));
const {rows, capabilities, key} = JSON.parse(readFileSync(0,'utf8'));
const before = variant === 'before';
const sent = [], results = [];
let row, count, wire;
const dispatcher = {dispatch(opts, hooks) {
  sent.push([String(opts.origin),opts.method,opts.path,count]);
  hooks.onConnect(()=>{});
  if (row.code === 'lost' || sent.length > 1) {
    hooks.onError(new Error('lost response'));
    return true;
  }
  const headers = ['content-type','application/json','location','/elsewhere','x-should-retry','true'];
  hooks.onHeaders(row.code,headers.map(k => Buffer.from(k)),()=>{},'');
  hooks.onData(Buffer.from(JSON.stringify(row.reply)));
  hooks.onComplete([]);
  return true;
}};
const client = new OpenAI({apiKey:'fixture',baseURL:'https://q4t.invalid/receipt/v1',
  maxRetries:2,fetchOptions:{dispatcher,redirect:'follow'},fetch:async (url, init)=>{
    assert.equal(init.dispatcher,dispatcher);
    const headers = new Headers(init.headers);
    count = headers.get('x-stainless-retry-count');
    wire = [headers.get('idempotency-key'),JSON.parse(init.body),init.redirect];
    return fetch(url,init);
  }});
for (row of rows) {
  sent.length = 0;
  wire = null;
  const request = structuredClone(row.body);
  let verdict, error = null;
  try {
    const value = before ?
      await helper.singleWriteClient(client).batches.create({...request,q4t_replay_only:true},
        {headers:{'Idempotency-Key':key}}) :
      await helper.recoverBatchWrite(client, request, {key,capabilities,signal:new AbortController().signal});
    if (!before) assert.deepEqual(value,row.reply);
    verdict='accept';
  } catch (e) {
    if (e instanceof OpenAI.APIConnectionError) verdict='lost';
    else if (e instanceof OpenAI.APIError) {
      verdict=String(e.status);
      error=e.error?.code ?? null;
    } else if (e instanceof TypeError && e.message==='Inconsistent Batch creation receipt') verdict='reject';
    else throw e;
  }
  assert.deepEqual(sent,[['https://q4t.invalid','POST','/receipt/v1/batches','0']],row.name);
  assert.deepEqual(wire,[key,{...row.body,q4t_replay_only:true},'error'],row.name);
  assert.deepEqual(row.body,request);
  assert.equal(client.maxRetries,2);
  assert.equal(client.fetchOptions.redirect,'follow');
  if (verdict==='409') assert.equal(error,row.reply.error.code);
  if (!before) assert.equal(verdict,typeof row.code==='number' && row.code>=300 && row.code<400 ?
    'lost' : row.expected,row.name);
  results.push([row.name,verdict,sent.length,count,error]);
}
console.log(JSON.stringify({version,async_:results}));

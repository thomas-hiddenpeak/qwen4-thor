// Native fetch handles redirects. The dispatcher never opens a socket.
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { pathToFileURL } from 'node:url';
const [root, variant, pkg] = process.argv.slice(2);
const guarded = variant !== 'base';
const { default: OpenAI } = await import(pathToFileURL(resolve(pkg, 'index.mjs')));
const { version } = JSON.parse(readFileSync(resolve(pkg, 'package.json')));
const { singleWriteClient } = guarded ?
  await import(pathToFileURL(resolve(root, 'write_client.mjs'))) : {};
const other = '/gateway/v1/files/unrelated';
let cases = {
  receipt: c => c.files.create({purpose:'user_data',
    file:new File(['rev794'],'release.txt',{type:'text/plain'})},
    {headers:{'Idempotency-Key':'example'},query:{q4t_replay_only:'true'}}),
  create: c => c.containers.create({name:'records'}),
  copy: c => c.containers.files.create('cntr_1',{file:new File(['rev794'],'release.txt',{type:'text/plain'})}),
  delete: c => c.files.delete('file_1', guarded ?
    {maxRetries:3,fetchOptions:{redirect:'follow'}} : {}),
  update: c => c.vectorStores.update('vs_1',{name:'records'}),
  chat: c => c.chat.completions.create({model:'q4t',messages:[{role:'user',content:'revision'}]}),
  generic: c => c.post('/agents/sessions',{body:{agent:'agent_1'}}),
};
const batch = {input_file_id:'file_1',endpoint:'/v1/chat/completions',completion_window:'24h',
  q4t_replay_only:true};
if (variant==='batch') cases = {
  batch:c=>c.batches.create(batch,{headers:{'Idempotency-Key':'example'}}),
};
const results = [];
let sent, kind, scenario, count;
const dispatcher = {dispatch(opts,hooks) {
  assert.equal(String(opts.origin),'https://q4t.invalid');
  sent.push([opts.method,opts.path,count]);
  assert.ok(sent.length===1 || (sent.length===2 && opts.path===other));
  hooks.onConnect(()=>{});
  if (scenario==='lost') {
    hooks.onError(new Error('lost response'));
    return true;
  }
  const status = sent.length===1 ? scenario : 200;
  const headers = ['content-type','application/json'];
  if (status!==200) headers.push('location',other,'x-should-retry','true');
  hooks.onHeaders(status,headers.map(k=>Buffer.from(k)),()=>{},'');
  hooks.onData(Buffer.from(status===200?'{"id":"retained","deleted":true}':'{"error":{"code":"test"}}'));
  hooks.onComplete([]);
  return true;
}};
const options = {dispatcher,redirect:'follow'};
const client = new OpenAI({apiKey:'fixture',baseURL:'https://q4t.invalid/gateway/v1',
  maxRetries:2,fetchOptions:options,fetch:async(url,init)=>{
    assert.equal(new URL(url).origin,'https://q4t.invalid');
    assert.equal(init.dispatcher,dispatcher);
    count = new Headers(init.headers).get('x-stainless-retry-count');
    if (kind==='batch') {
      assert.equal(new Headers(init.headers).get('idempotency-key'),'example');
      assert.deepEqual(JSON.parse(init.body),batch);
    }
    if (kind==='receipt') {
      assert.equal(new Headers(init.headers).get('idempotency-key'),'example');
      assert.equal(new URL(url).search,'?q4t_replay_only=true');
    }
    if (kind==='copy' || kind==='receipt') {
      const file = init.body.get('file');
      assert.equal(file.name,'release.txt');
      assert.equal(await file.text(),'rev794');
    } else if (init.method.toUpperCase()==='POST') {
      assert.ok(JSON.parse(init.body));
    }
    return fetch(url,init);
  }});
const original = client.request;
for (kind of Object.keys(cases)) {
  if (!guarded && kind==='receipt') continue;
  for (scenario of guarded ? [200,301,302,303,307,308,429,503,'lost'] : [307,308]) {
    sent = [];
    const scoped = guarded ? singleWriteClient(client) : client.withOptions({maxRetries:0});
    if (guarded) {
      assert.throws(()=>scoped.withOptions({maxRetries:2}), /Configure options/);
      assert.equal(sent.length,0);
    }
    let outcome, twice = false;
    try {
      const result = await cases[kind](scoped);
      assert.equal(result.id,'retained');
      outcome = 'ok';
    } catch (error) {
      if (!(error instanceof OpenAI.APIError)) throw error;
      outcome = error.status ?? 'network';
    }
    if (guarded) {
      await assert.rejects(async()=>scoped.files.delete('second'), /already used/);
      twice = true;
    }
    assert.equal(client.request,original);
    assert.equal(client.maxRetries,2);
    assert.equal(options.redirect,'follow');
    results.push([kind,scenario,outcome,sent,twice]);
  }
}
console.log(JSON.stringify({version,async_:results}));

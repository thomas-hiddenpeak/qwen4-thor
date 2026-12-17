import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {resolve} from 'node:path';
import {pathToFileURL} from 'node:url';
const {ChatClient} = await import(pathToFileURL(resolve(process.argv[2], 'tools/examples/js/chat_client.mjs')));
const {default: OpenAI} = await import(pathToFileURL(resolve(process.argv[3], 'index.mjs')));
const version = JSON.parse(readFileSync(resolve(process.argv[3], 'package.json'))).version;
const {requests, wire} = JSON.parse(readFileSync(0,'utf8'));
const calls = [], history = {}, queue = [];
const api = new ChatClient(OpenAI, {baseURL:'https://q4t.invalid/v1', apiKey:'fixture',
  fetchImpl:async (url, init) => {
    const name = queue.shift(), row = requests[name], u = new URL(url);
    assert.equal(init.method, row.method);
    assert.equal(u.origin, 'https://q4t.invalid');
    assert.equal(u.pathname, row.path.split('?')[0]);
    if (init.method==='POST') {
      assert.deepEqual(JSON.parse(init.body),{...JSON.parse(wire[name+'.request']),cancel_token:'a'.repeat(64)});
      assert.equal(new Headers(init.headers).get('idempotency-key'),row.keyed?'key-'+row.keyed:null);
    } else assert.equal(u.searchParams.get('q4t_history_id'),row.history[0]);
    calls.push(name);
    return new Response(wire[name+'.wire'],{headers:{'content-type':row.media,
      'x-q4t-chat-history':row.history[0],'content-length':String(row.bytes)}});
  }});
for (const name of ['create-a','lookup-a','create-b','create-c','lookup-c','create-d']) {
  const kind=name.at(-1), row=requests[name], replay=name.startsWith('lookup');
  const input={...JSON.parse(wire['create-'+kind+'.request']),cancel_token:'a'.repeat(64)};
  queue.push(name);
  const options={withHistoryId:true};
  if (row.keyed) Object.assign(options,{key:'key-'+row.keyed,capabilities:JSON.parse(wire['capabilities.wire'])});
  const info=replay ? await api.recoverStoredCompletion(input,{...options,expectedHistoryId:history['create-'+kind]})
    : row.keyed ? await api.createStoredCompletion(input,options) : await api.chat(input,options);
  assert.equal(info.completion.id,input.request_id);
  assert.equal(info.historyId,row.history[0]);
  history[name]=info.historyId;
  if (!replay && ['b','c'].includes(kind)) {
    queue.push('detail-'+kind,'messages-'+kind);
    const turn=await api.storedTurn(input.request_id,input,{expectedHistoryId:info.historyId});
    assert.equal(turn.historyId,info.historyId);
    assert.deepEqual(turn.messages,input.messages);
  }
  assert.equal(queue.length,0);
}
console.log(JSON.stringify({['node-'+version]:{calls,history}}));

/** Exercise a separate checkpoint issuer or consumer with an in-memory SDK transport. */
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { pathToFileURL } from 'node:url';

const [root, pkg] = process.argv.slice(2);
const { default: OpenAI } = await import(pathToFileURL(resolve(pkg, 'index.mjs')));
const { version } = JSON.parse(readFileSync(resolve(pkg, 'package.json')));
const reader = await import(pathToFileURL(resolve(root, 'tools/serve_responses/stream_client.mjs')));
const results = {};
const capabilities = {responses:{creation_receipt:{
  header:'Idempotency-Key', requires_store:true, lookup_field:'q4t_replay_only',
  lookup_value:true, recovery:'retrieve_original_resource_or_stream',
  missing_receipt:'stored_write_outcome_unknown'}}};
const auth = {key:Buffer.alloc(32,'q'), scope:'fixture/project'};
const [cases,tokens] = JSON.parse(readFileSync(0,'utf8'));
for (const [name,row] of Object.entries(cases)) {
  const {rid,body,beta,route,stream} = row;
  const issuing = Object.hasOwn(row,'status'), sent = [];
  const sdk = new OpenAI({baseURL:'https://q4t.invalid/v1', apiKey:'fixture', maxRetries:0,
    fetch:async (url,init) => {
      const u = new URL(url);
      assert.equal(sent.length,0);
      assert.equal(u.origin,'https://q4t.invalid');
      assert.equal(init.method,['key','cancel'].includes(route) ? 'POST' : 'GET');
      const path = '/v1/responses' + (route === 'key' ? '' : '/'+rid);
      assert.equal(u.pathname,path + (route === 'cancel' ? '/cancel' : ''));
      if (route === 'key') {
        assert.equal(new Headers(init.headers).get('Idempotency-Key'),'original');
        assert.deepEqual(JSON.parse(init.body),{...body,q4t_replay_only:true});
      } else if (route === 'cancel' && init.body) {
        assert.deepEqual(JSON.parse(init.body),{});
      } else assert.ok(!init.body);
      if (row.multi) assert.equal(new Headers(init.headers).get('OpenAI-Beta'),'responses_multi_agent=v1');
      sent.push([init.method,[...u.searchParams].sort()]);
      return new Response(row.saved,{headers:{'content-type':stream ? 'text/event-stream' : 'application/json'}});
    }});
  const cursor = new reader.ResponseStreamCursor(rid);
  const options = {beta,multiAgent:row.multi};
  const token = tokens?.[row.origin];
  if (token) options.pending = reader.ResponsePending.fromCheckpoint(token,{...auth,responseId:rid});
  let state,reply;
  try {
    if (route === 'key') {
      if (!issuing) options.responseId = rid;
      reply = await reader.recoverStoredResponse(sdk,body,{...options,key:'original',capabilities});
    } else if (route === 'get' || route === 'cancel') {
      const read = route === 'get' ? reader.retrieveStoredResponse : reader.cancelBackgroundResponse;
      reply = await read(sdk,body,{...options,responseId:rid});
    } else {
      const read = route === 'replay' ? reader.replayStoredResponse : reader.resumeStoredResponse;
      reply = await read(sdk,body,{...options,cursor});
    }
  } catch (err) {
    if (err instanceof reader.ResponsePending && issuing) {
      assert.equal(err.status,row.status);
      assert.equal(err.response_id,rid);
      state = err.checkpoint ? err.checkpoint(auth) : 'pending';
    } else if (err instanceof reader.ResponseStreamProtocolError && !issuing && !row.valid) {
      assert.equal(err.response_id,rid);
      state = 'rejected';
    } else throw new Error(name,{cause:err});
  }
  if (reply) {
    assert.ok(!issuing && reply.id === rid && reply.status === 'completed',name);
    const calls = reader.responseClientCalls(reply,{request:body});
    assert.deepEqual(calls.map(c=>c.call_id),row.calls);
    if (row.answer !== null) assert.equal(reply.output.at(-1).content[0].text.trim(),row.answer);
    else if (!calls.length) assert.equal(reader.responseStructuredText(reply,{request:body}),'{"revision": 792}');
    state = calls.length ? 'calls' : 'answer';
  }
  if (token) assert.equal(options.pending.checkpoint(auth),token,name);
  results[name] = [sent,state,cursor.sequence_number,cursor.terminal];
}
console.log(JSON.stringify({tag:'node-'+version,node:results}));

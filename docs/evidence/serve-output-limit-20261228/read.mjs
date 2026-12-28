/** Feed both event and resource receipts through the installed SDK, without network I/O. */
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
for (const [name, row] of Object.entries(JSON.parse(readFileSync(0, 'utf8')))) {
  const {rid,body,beta,route,include} = row;
  const sent = [], multiAgent = row.multi;
  const sdk = new OpenAI({ baseURL:'https://q4t.invalid/v1', apiKey:'fixture', maxRetries:0,
    fetch: async (url,init) => {
      const u = new URL(url);
      assert.equal(sent.length,0);
      assert.equal(u.origin,'https://q4t.invalid');
      assert.equal(init.method,route === 'key' ? 'POST' : 'GET');
      assert.equal(u.pathname,'/v1/responses' + (route === 'key' ? '' : '/'+rid));
      if (route === 'key') {
        assert.equal(new Headers(init.headers).get('Idempotency-Key'),'original');
        assert.deepEqual(JSON.parse(init.body),{...body,q4t_replay_only:true});
      } else assert.ok(!init.body);
      sent.push([init.method,[...u.searchParams].sort()]);
      if (multiAgent) assert.equal(new Headers(init.headers).get('OpenAI-Beta'),'responses_multi_agent=v1');
      const stream = row.stream;
      return new Response(stream ? row.wire : row.saved,{headers:{
        'content-type':stream ? 'text/event-stream' : 'application/json'}});
    } });
  const auth = {scope:'limits',key:Buffer.alloc(32,'q')};
  let cursor = new reader.ResponseStreamCursor(), token;
  if (row.prefix.length) {
    await assert.rejects(reader.readResponseTerminal(row.prefix,{request:body,cursor}),/before a terminal/);
    assert.equal(cursor.sequence_number,1);
    token = cursor.checkpoint(auth);
    cursor = reader.ResponseStreamCursor.fromCheckpoint(token,{...auth,responseId:rid});
  }
  let reply,state;
  try {
    if (route === 'key') {
      reply = await reader.recoverStoredResponse(sdk,body,{key:'original',capabilities,beta,multiAgent});
    } else if (route === 'get') {
      reply = await reader.retrieveStoredResponse(sdk,body,{responseId:rid,beta,multiAgent,retrievalInclude:row.get_include ?? []});
    } else {
      const read = route === 'replay' ? reader.replayStoredResponse : reader.resumeStoredResponse;
      reply = await read(sdk,body,{cursor,beta,multiAgent,retrievalInclude:include});
    }
  } catch (error) {
    if (error instanceof reader.ResponsePending) {
      assert.equal(error.response_id,rid);
      assert.equal(error.status,row.pending);
      state = error.status;
    } else {
      assert.ok(error instanceof reader.ResponseStreamProtocolError, name+' '+error);
      assert.ok(error.response_id === rid || (route === 'key' && error.response_id == null),name);
      state = 'rejected';
    }
  }
  if (reply) {
    assert.equal(reply.id,rid);
    assert.equal(reply.status,'completed');
    const calls = reader.responseClientCalls(reply,{request:body});
    assert.deepEqual(calls.map(c=>c.call_id),row.calls);
    if (row.answer !== null) assert.equal(reply.output.at(-1).content[0].text.trim(),row.answer);
    else if (!calls.length) assert.equal(reader.responseStructuredText(reply,{request:body}),'{"revision": 792}');
    state = calls.length ? 'calls' : 'answer';
  }
  if (token && (state === 'rejected' || route === 'replay'))
    assert.equal(cursor.checkpoint(auth),token,name);
  results[name] = [sent,state,cursor.sequence_number,cursor.terminal];
}
console.log(JSON.stringify({tag:'node-'+version,node:results}));

/** Consume Python checkpoints with installed OpenAI Node SDKs. */
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { pathToFileURL } from 'node:url';

const [root,pkg] = process.argv.slice(2);
const { default: OpenAI } = await import(pathToFileURL(resolve(pkg, 'index.mjs')));
const { version } = JSON.parse(readFileSync(resolve(pkg, 'package.json')));
const reader = await import(pathToFileURL(resolve(root, 'tools/serve_responses/stream_client.mjs')));
const auth = { key: Uint8Array.from({length:32}, (_, i) => i), scope:'project/docs' };
const { rows, tokens, live, vectors } = JSON.parse(readFileSync(0, 'utf8'));
const results = {};
for (const [name,row] of Object.entries(rows)) {
  const { rid, action, body, beta } = row;
  const saved = tokens[row.label], reads = [];
  const cursor = row.events ? null : live ? new reader.ResponseStreamCursor(rid)
    : reader.ResponseStreamCursor.fromCheckpoint(saved, { ...auth, responseId: rid });
  if (live) {
    await assert.rejects(reader.readResponseTerminal(vectors[row.label].prefix, { request: body, cursor }),
      /before a terminal/);
    assert.equal(cursor.checkpoint(auth), saved);
  }
  const sdk = new OpenAI({ baseURL: 'https://q4t.invalid/v1', apiKey: 'fixture', maxRetries: 0,
    fetch: async (url, init) => {
      const u = new URL(url);
      assert.equal(init.method, 'GET');
      assert.ok(init.body == null);
      assert.equal(u.origin, 'https://q4t.invalid');
      assert.equal(u.pathname, '/v1/responses/' + rid);
      const params = beta ? {beta:'true'} : {};
      if (action !== 'lookup') params.stream = 'true';
      if (action === 'resume') params.starting_after = String(row.after);
      assert.deepEqual([...u.searchParams].sort(), Object.entries(params).sort());
      assert.equal(reads.length, 0);
      assert.equal(new Headers(init.headers).get('x-stainless-retry-count'), '0');
      reads.push(action);
      return new Response(row.payload, { headers: {
        'content-type': action === 'lookup' ? 'application/json' : 'text/event-stream' } });
    } });
  let value,state;
  try {
    if (action === 'lookup') {
      value = await reader.readResponseTerminal(row.events ?? [], {request:body,cursor,
        retrieveStored:id => sdk.responses.retrieve(id, beta ? {beta:true} : {})});
    } else {
      const read = action === 'resume' ? reader.resumeStoredResponse : reader.replayStoredResponse;
      value = await read(sdk, body, { cursor,beta });
    }
  } catch (exc) {
    assert.ok(exc instanceof reader.ResponseStreamProtocolError, name + ' ' + exc);
    assert.equal(exc.response_id, rid);
    state = exc.message;
  }
  if (value) {
    assert.equal(value.id, rid);
    assert.equal(value.status, 'completed');
    assert.equal(reader.responseClientCalls(value,{request:body}).length,1);
    state = 'delivered';
  }
  results[name]=[reads,state];
  if (cursor) results[name].push(cursor.sequence_number,cursor.terminal,cursor.checkpoint(auth)===saved);
}
console.log(JSON.stringify({tag:'node-'+version,node:results}));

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
  const { rid, body, saved, beta, mode } = row;
  let { after, wire } = row;
  let reads = [];
  const sdk = new OpenAI({ baseURL: 'https://q4t.invalid/v1', apiKey: 'fixture', maxRetries: 0,
    fetch: async (url, init) => {
      const u = new URL(url);
      const keyed = mode.startsWith('key-');
      assert.equal(init.method, keyed ? 'POST' : 'GET');
      assert.equal(u.origin, 'https://q4t.invalid');
      assert.equal(u.pathname, '/v1/responses' + (keyed ? '' : '/'+rid));
      if (keyed) {
        assert.equal(new Headers(init.headers).get('Idempotency-Key'), 'original');
        assert.deepEqual(JSON.parse(init.body), {...body, q4t_replay_only:true});
      }
      const stream = !reads.length && !['get','key-json'].includes(mode);
      assert.equal(reads.length, !stream && mode === 'lookup' ? 1 : 0);
      const query = stream && !keyed ? { stream: 'true' } : {};
      if (beta) query.beta = 'true';
      if (stream && after !== null) query.starting_after = String(after);
      assert.deepEqual([...u.searchParams].sort(), Object.entries(query).sort());
      reads.push(stream);
      return new Response(stream ? wire : saved, { headers: {
        'content-type': stream ? 'text/event-stream' : 'application/json' } });
    } });
  const cursor = new reader.ResponseStreamCursor(rid, after);
  let value, state;
  try {
    if (mode.startsWith('key-')) {
      value = await reader.recoverStoredResponse(sdk, body, { key:'original', capabilities, beta });
    } else if (mode === 'lookup') {
      const params = beta ? {beta:true} : {};
      const events = await sdk.responses.retrieve(rid, { stream: true, ...params });
      value = await reader.readResponseTerminal(events, { cursor, request: body,
        retrieveStored: id => sdk.responses.retrieve(id, params) });
    } else if (mode === 'get') {
      value = await reader.retrieveStoredResponse(sdk, body, { responseId: rid, beta });
    } else {
      value = await reader.resumeStoredResponse(sdk, body, { cursor, beta });
    }
  } catch (exc) {
    if (name.startsWith('sibling/null/') && exc instanceof TypeError && exc.stack.includes('addOutputText')) {
      state = 'sdk-error';
    } else {
      assert.ok(exc instanceof reader.ResponseStreamProtocolError, name + ' ' + exc);
      assert.equal(exc.response_id, rid);
      state = 'rejected';
    }
  }
  if (value) {
    assert.equal(value.id, rid);
    state = value.status;
    const calls = reader.responseClientCalls(value, { request: body });
    if (name.includes('/native/')) {
      assert.deepEqual(calls.map(c => c.call_id),row.calls);
      state = 'plain';
    } else {
      const text = reader.responseStructuredText(value, { request: body });
      if (text != null) {
        assert.equal(text, '{"revision": 792}');
        state = 'answer';
      }
      if (calls.length) {
        assert.deepEqual(calls.map(x => x.call_id), row.calls);
        state = text == null ? 'tool' : 'both';
      }
    }
  }
  results[name] = [reads, state, cursor.terminal, cursor.sequence_number];
  if (row.repair && state === 'rejected') {
    after = 1;
    reads = [];
    wire = row.repair;
    const retried = await reader.resumeStoredResponse(sdk, body, { cursor, beta });
    assert.deepEqual(reader.responseClientCalls(retried, { request:body }).map(x=>x.call_id),row.calls);
    assert.equal(reader.responseStructuredText(retried, { request:body }),null);
    results[name].push([reads, cursor.terminal, cursor.sequence_number]);
  }
}
console.log(JSON.stringify({ tag: 'node-' + version, node: results }));

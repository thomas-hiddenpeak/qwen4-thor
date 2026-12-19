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
for (const [name, row] of Object.entries(JSON.parse(readFileSync(0, 'utf8')))) {
  const { rid, after, body, saved, wire, beta, mode } = row;
  const reads = [];
  const sdk = new OpenAI({ baseURL: 'https://q4t.invalid/v1', apiKey: 'fixture', maxRetries: 0,
    fetch: async (url, init) => {
      const u = new URL(url);
      assert.equal(init.method, 'GET');
      assert.equal(u.origin, 'https://q4t.invalid');
      assert.equal(u.pathname, '/v1/responses/' + rid);
      const stream = !reads.length && mode !== 'get';
      assert.equal(reads.length, !stream && mode === 'lookup' ? 1 : 0);
      const query = stream ? { stream: 'true' } : {};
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
    if (mode === 'lookup') {
      const events = await sdk.responses.retrieve(rid, { stream: true });
      value = await reader.readResponseTerminal(events, { cursor, request: body,
        retrieveStored: id => sdk.responses.retrieve(id) });
    } else if (mode === 'get') {
      value = await reader.retrieveStoredResponse(sdk, body, { responseId: rid, beta });
    } else {
      value = await reader.resumeStoredResponse(sdk, body, { cursor, beta });
    }
  } catch (exc) {
    assert.ok(exc instanceof reader.ResponseStreamProtocolError, name + ' ' + exc);
    assert.equal(exc.response_id, rid);
    state = 'rejected';
  }
  if (value) {
    assert.equal(value.id, rid);
    state = value.status;
    const calls = reader.responseClientCalls(value, { request: body });
    const text = reader.responseStructuredText(value, { request: body });
    if (text != null) {
      assert.equal(text, calls.length ? '{"revision": 791}' : '{"revision": 792}');
      state = 'answer';
    }
    if (calls.length) {
      assert.deepEqual(calls.map(x => x.call_id), ['call_878']);
      state = text == null ? 'tool' : 'tool-and-commentary';
    }
  }
  results[name] = [reads, state, cursor.terminal, cursor.sequence_number];
}
console.log(JSON.stringify({ tag: 'node-' + version, node: results }));

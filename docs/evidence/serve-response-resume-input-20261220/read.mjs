/** Read synthetic and recorded events through an SDK-local fetch stub. */
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { pathToFileURL } from 'node:url';

const [root, pkg] = process.argv.slice(2);
const { default: OpenAI } = await import(pathToFileURL(resolve(pkg, 'index.mjs')));
const { version } = JSON.parse(readFileSync(resolve(pkg, 'package.json')));
const reader = await import(pathToFileURL(resolve(root, 'tools/serve_responses/stream_client.mjs')));
const auth = { key: Uint8Array.from({ length: 32 }, (_, i) => i), scope: '团队/fixture/flow' };
const results = {};
for (const [name, row] of Object.entries(JSON.parse(readFileSync(0, 'utf8')))) {
  const { mode, rid, position, resume: request = row.request } = row;
  for (const beta of [false, true]) {
    const sent = [];
    const resumable = mode === 'live' || mode === 'signed';
    const sdk = new OpenAI({ apiKey: 'fixture', baseURL: 'https://q4t.invalid/v1', maxRetries: 2,
      fetch: async (url, init) => {
        const u = new URL(url);
        assert.equal(init.method, 'GET');
        assert.ok(!init.body && sent.length < 2);
        assert.equal(u.origin, 'https://q4t.invalid');
        assert.equal(u.pathname, '/v1/responses/' + rid);
        const first = !sent.length && resumable;
        const query = beta ? { beta: 'true' } : {};
        if (mode !== 'get') {
          query.stream = 'true';
          if (!first) query.starting_after = String(position);
        }
        assert.deepEqual([...u.searchParams].sort(), Object.entries(query).sort());
        sent.push(u.pathname + u.search);
        return new Response(first ? row.prefix : row.raw, { headers: {
          'content-type': mode === 'get' ? 'application/json' : 'text/event-stream' } });
      } });
    let cursor = new reader.ResponseStreamCursor(rid, mode === 'numeric' ? position : null);
    let token;
    if (resumable) {
      await assert.rejects(reader.resumeStoredResponse(sdk, row.request, { cursor, beta }), /before a terminal/);
      assert.equal(cursor.sequence_number, 1);
      assert.equal(cursor.saw_output, false);
      token = row.token ?? cursor.checkpoint(auth);
      if (mode === 'signed') {
        cursor = reader.ResponseStreamCursor.fromCheckpoint(token, { ...auth, responseId: rid });
      }
    }
    let value = null, error = null, result;
    try {
      result = mode === 'get'
        ? await reader.retrieveStoredResponse(sdk, request, { responseId: rid, beta })
        : await reader.resumeStoredResponse(sdk, request, { cursor, beta });
    } catch (exc) {
      assert.ok(resumable && exc instanceof reader.ResponseStreamProtocolError, name + ' ' + exc);
      error = exc.message;
      assert.equal(cursor.checkpoint(auth), token);
    }
    if (!error) {
      assert.equal(result.id, rid);
      assert.equal(result.status, 'completed');
      const options = { request, responseId: rid };
      const calls = reader.responseClientCalls(result, options);
      const text = reader.responseStructuredText(result, options);
      assert.notEqual(Boolean(calls.length), Boolean(text));
      value = calls.length ? calls.map(x => x.call_id) : text;
    }
    results[name + (beta ? '/beta' : '/ordinary')] = {
      sent, terminal: cursor.terminal, sequence: cursor.sequence_number, value, error,
    };
  }
}
console.log(JSON.stringify({ tag: 'node-' + version, node: results }));

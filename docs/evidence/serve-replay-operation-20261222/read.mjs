/** Compare suffix and one explicit full replay using the same local client. */
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { pathToFileURL } from 'node:url';

const [root,pkg] = process.argv.slice(2);
const { default: OpenAI } = await import(pathToFileURL(resolve(pkg, 'index.mjs')));
const { version } = JSON.parse(readFileSync(resolve(pkg, 'package.json')));
const reader = await import(pathToFileURL(resolve(root, 'tools/serve_responses/stream_client.mjs')));
const results = {};
for (const [name, row] of Object.entries(JSON.parse(readFileSync(0, 'utf8')))) {
  const { rid, after, mode, body, beta } = row;
  const cursor = new reader.ResponseStreamCursor(rid, after);
  const before = JSON.stringify(body);
  let observed, frozen;
  results[name] = [];
  for (const replay of [false, true]) {
    const reads = [], traces = [];
    const headers = row.agents ? { "OpenAI-Beta": "responses_multi_agent=v1" } : {};
    const sdk = new OpenAI({ baseURL: 'https://q4t.invalid/v1', apiKey: 'fixture', maxRetries: 0,
      fetch: async (url, init) => {
        const u = new URL(url);
        assert.equal(init.method, 'GET');
        assert.ok(init.body == null);
        assert.equal(u.origin, 'https://q4t.invalid');
        assert.equal(u.pathname, '/v1/responses/' + rid);
        assert.equal(new Headers(init.headers).get('openai-beta'), headers['OpenAI-Beta'] ?? null);
        const stream = !reads.length;
        assert.ok(stream || (!replay && mode === 'lookup' && reads.length === 1));
        const query = stream ? { stream: 'true' } : {};
        if (beta) query.beta = 'true';
        if (stream && !replay && after !== null) query.starting_after = String(after);
        assert.deepEqual([...u.searchParams].sort(), Object.entries(query).sort());
        if (replay) traces.push([init.method, u.pathname, query,
          new Headers(init.headers).get('x-stainless-retry-count'),
          !beta || sdk.beta?.responses ? 'resource' : 'resource_query']);
        reads.push(stream);
        return new Response(replay ? row.full : stream ? row.wire : row.saved, { headers: {
          'content-type': stream ? 'text/event-stream' : 'application/json' } });
      } });
    let value, state;
    try {
      if (replay) {
        value = await reader.replayStoredResponse(sdk, body, { cursor, observed, beta, multiAgent: row.agents });
      } else if (mode === 'lookup') {
        const params = beta ? { beta:true } : {};
        const events = await sdk.responses.retrieve(rid, { stream: true, starting_after: after, ...params }, { headers });
        value = await reader.readResponseTerminal(events, { cursor, request: body,
          retrieveStored: id => sdk.responses.retrieve(id, params, { headers }) });
      } else {
        value = await reader.resumeStoredResponse(sdk, body, { cursor, beta, multiAgent: row.agents });
      }
    } catch (exc) {
      assert.ok(replay && exc instanceof reader.ResponseStreamProtocolError, name + ' ' + exc);
      assert.equal(exc.response_id, rid);
      state = exc.message;
    }
    if (value) {
      assert.equal(value.id, rid);
      assert.equal(value.status, row.status);
      state = 'delivered';
      if (name.includes('/typed')) {
        assert.equal(reader.responseStructuredText(value, { request: body }), '{"revision": 792}');
      }
      if (!replay) {
        observed = name.endsWith('-raw') ? JSON.parse(row.saved) : value;
        if (row.remove) delete observed[row.remove];
        Object.assign(observed, row.change);
        frozen = JSON.stringify(observed);
      }
    }
    assert.equal(JSON.stringify(observed), frozen);
    results[name].push([reads, state, cursor.terminal, cursor.sequence_number]);
    if (replay) results[name].push(traces);
    assert.equal(JSON.stringify(body), before);
  }
}
console.log(JSON.stringify({ tag: 'node-' + version, node: results }));

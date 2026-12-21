/** Observe the official Node client's outgoing query and the public terminal. */
import assert from 'node:assert/strict';
import { createHash } from 'node:crypto';
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { pathToFileURL } from 'node:url';

const [root, pkg] = process.argv.slice(2);
const { default: OpenAI } = await import(pathToFileURL(resolve(pkg, 'index.mjs')));
const { version } = JSON.parse(readFileSync(resolve(pkg, 'package.json')));
const reader = await import(pathToFileURL(resolve(root, 'tools/serve_responses/stream_client.mjs')));

function project(value) {
  const { id, status, error, incomplete_details: limit, usage } = value;
  return { id, state: status, error: error ? [error.code, error.type, error.message] : null,
    limit: limit?.reason ?? null, tokens: [usage.input_tokens, usage.output_tokens, usage.total_tokens] };
}

const node = {};
for (const [name, row] of Object.entries(JSON.parse(readFileSync(0, 'utf8')))) {
  const { rid, request, beta } = row;
  const original = structuredClone(request);
  const cursor = 'last' in row ? new reader.ResponseStreamCursor(rid, row.last - 1) : null;
  let observed;
  const series = node[name] = [];
  for (const [step, read] of [['lookup', reader.retrieveStoredResponse],
    ['resume', reader.resumeStoredResponse], ['replay', reader.replayStoredResponse]]) {
    const calls = [];
    const sdk = new OpenAI({ baseURL: 'https://q4t.invalid/v1', apiKey: 'fixture', maxRetries: 0,
      fetch: async (url, init) => {
        const u = new URL(url);
        const headers = new Headers(init.headers);
        assert.equal(u.origin, 'https://q4t.invalid');
        assert.equal(init.method, 'GET');
        assert.ok(init.body == null && !headers.has('openai-beta') && !calls.length);
        const content = row[step];
        calls.push({ method: init.method, path: u.pathname, query: [...u.searchParams].sort(),
          retry: headers.get('x-stainless-retry-count'),
          sha256: createHash('sha256').update(content).digest('hex') });
        const kind = step === 'lookup' ? 'application/json' : 'text/event-stream';
        return new Response(content, { status: row.status ?? 200, headers: { 'content-type': kind } });
      } });
    const options = step === 'lookup' ? { responseId: rid, beta } : { cursor, beta };
    if (step === 'replay') options.observed = observed;
    const access = beta && !sdk.beta?.responses ? 'resource_query' : 'resource';
    let value;
    try {
      value = await read(sdk, request, options);
    } catch (exc) {
      assert.ok(exc instanceof OpenAI.NotFoundError && !cursor && step === 'lookup');
      assert.deepEqual(request, original);
      assert.equal(calls.length, 1);
      const result = { ...exc.error, status: exc.status, exception: exc.constructor.name };
      series.push({ step, call: calls[0], result, access, cursor: null });
      break;
    }
    assert.ok(cursor);
    if (step === 'lookup') observed = value;
    assert.deepEqual(project(value), project(observed));
    assert.deepEqual(request, original);
    assert.equal(calls.length, 1);
    assert.equal(cursor.response_id, rid);
    series.push({ step, call: calls[0], result: project(value), access,
      cursor: [cursor.sequence_number, cursor.terminal] });
  }
}
console.log(JSON.stringify({ sdk: 'node-' + version, node }));

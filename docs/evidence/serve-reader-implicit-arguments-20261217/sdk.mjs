import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { pathToFileURL } from 'node:url';

const load = (...path) => import(pathToFileURL(resolve(...path)));
const { default: OpenAI } = await load(process.argv[3], 'index.mjs');
const { readResponseTerminal, responseClientCalls, ResponseStreamProtocolError } =
  await load(process.argv[2], 'tools/serve_responses/stream_client.mjs');
const version = JSON.parse(readFileSync(resolve(process.argv[3], 'package.json'))).version;
const cases = [];
for (const row of JSON.parse(readFileSync(0, 'utf8'))) {
  const sent = [], outcomes = [];
  for (const stream of [false, true]) {
    const client = new OpenAI({
      apiKey: 'local', baseURL: 'https://q4t.invalid/v1', maxRetries: 0,
      fetch: async (target, init) => {
        const url = new URL(target);
        assert.equal(url.host, 'q4t.invalid');
        assert.equal(init.method, 'GET');
        assert.equal(url.pathname, '/v1/responses/' + row.id);
        assert(!init.body && sent.length < 2);
        assert.deepEqual(url.searchParams.getAll('stream'), stream ? ['true'] : []);
        assert([...url.searchParams.keys()].every(k => ['stream', 'beta'].includes(k)));
        sent.push([init.method, url.pathname, stream, new Headers(init.headers).get('x-stainless-retry-count')]);
        const headers = {'content-type': stream ? 'text/event-stream' : 'application/json'};
        return new Response(stream ? row.wire : row.raw, {status: 200, headers});
      },
    });
    try {
      const options = {request: row.request};
      const result = stream
        ? await readResponseTerminal(await client.responses.retrieve(row.id, {stream: true}), options)
        : await client.responses.retrieve(row.id);
      const calls = responseClientCalls(result, options);
      assert.deepEqual(calls, JSON.parse(row.raw).output);
      outcomes.push('ok');
    } catch (error) {
      if (!(error instanceof ResponseStreamProtocolError)) throw error;
      outcomes.push(error.message);
    }
  }
  assert.equal(sent.length, 2);
  cases.push({name: row.name, mode: 'node', sent, outcomes});
}
console.log(JSON.stringify({sdk:'node-' + version, cases}));

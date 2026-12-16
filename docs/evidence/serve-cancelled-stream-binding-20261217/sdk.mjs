import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { pathToFileURL } from 'node:url';
import assert from 'node:assert/strict';

const load = (...path) => import(pathToFileURL(resolve(...path)));
const { default: OpenAI, APIError } = await load(process.argv[3], 'index.mjs');
const { readResponseTerminal, ResponseStreamProtocolError } =
  await load(process.argv[2], 'tools/serve_responses/stream_client.mjs');
const version = JSON.parse(readFileSync(resolve(process.argv[3], 'package.json'))).version;
const cases = [];
for (const row of JSON.parse(readFileSync(0, 'utf8'))) {
  const sent = [];
  const client = new OpenAI({
    apiKey: 'offline', baseURL: 'https://q4t.invalid/v1', maxRetries: 0,
    fetch: async (target, init) => {
      const url = new URL(target);
      assert.equal(url.host, 'q4t.invalid');
      assert.equal(init.method, 'GET');
      assert.equal(url.pathname, '/v1/responses/' + row.id);
      assert(!init.body && sent.length < 2);
      const replay = !sent.length;
      assert.deepEqual(url.searchParams.getAll('stream'), replay ? ['true'] : []);
      assert([...url.searchParams.keys()].every(k => ['beta', 'stream'].includes(k)));
      sent.push([init.method, url.pathname, replay, new Headers(init.headers).get('x-stainless-retry-count')]);
      const headers = {'content-type': replay ? 'text/event-stream' : 'application/json'};
      return new Response(replay ? row.replay : row.raw, {status: replay ? 200 : row.status, headers});
    },
  });
  let outcome;
  try {
    const events = await client.responses.retrieve(row.id, {stream: true});
    const resource = await readResponseTerminal(events, {
      request: row.body, retrieveStored: id => client.responses.retrieve(id),
    });
    assert.equal(resource.id, row.id);
    outcome = resource.status;
    assert.deepEqual(resource.output, JSON.parse(row.raw).output);
  } catch (error) {
    if (error instanceof ResponseStreamProtocolError) outcome = 'invalid';
    else if (error instanceof APIError) {
      assert.equal(error.code, JSON.parse(row.raw).error.code);
      outcome = error.status;
    } else throw error;
  }
  assert.equal(sent.length, 2, row.name);
  cases.push({name: row.name, mode: 'node', sent, outcome});
}
console.log(JSON.stringify({sdk: 'node-' + version, cases}));

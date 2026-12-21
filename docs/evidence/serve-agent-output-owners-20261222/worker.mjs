import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { pathToFileURL } from 'node:url';
import { resolve } from 'node:path';

const [dir, installation, version] = process.argv.slice(2);
const reader = await import(pathToFileURL(resolve(dir, 'stream_client.mjs')));
const { default: OpenAI } = await import(pathToFileURL(resolve(installation, 'index.mjs')));
assert.equal(JSON.parse(readFileSync(resolve(installation, 'package.json'))).version, version);
const results = {};
for (const [name, row] of Object.entries(JSON.parse(readFileSync(0, 'utf8')))) {
  const id = row.response.id;
  const calls = [];
  const sdk = new OpenAI({ apiKey: 'fixture', baseURL: 'https://q4t.invalid/v1', maxRetries: 0,
    fetch: async (url, init) => {
      const target = new URL(url);
      assert.equal(target.host, 'q4t.invalid');
      assert.equal(init.method, row.get === null ? 'POST' : 'GET');
      assert.equal(target.pathname, '/v1/responses' + (init.method === 'POST' ? '' : '/' + id));
      const stream = row.events !== null && !calls.length;
      if (row.get !== null) {
        assert.deepEqual(target.searchParams.getAll('include[]'), row.get);
        assert.equal(target.searchParams.get('stream') === 'true', stream);
        assert.equal(target.searchParams.get('starting_after'), row.resume ? '1' : null);
      } else assert.deepEqual(JSON.parse(init.body), row.request);
      calls.push(init.method);
      if (stream) {
        const body = row.events.map(e => 'event: ' + e.type + '\ndata: ' + JSON.stringify(e) + '\n\n').join('');
        return new Response(body, { headers: { 'content-type': 'text/event-stream' } });
      }
      return new Response(JSON.stringify(row.response), { headers: { 'content-type': 'application/json' } });
    } });
  const request = row.request;
  const cursor = new reader.ResponseStreamCursor(id, row.resume ? 1 : undefined);
  const params = { include: row.get, stream: row.events !== null, ...(row.resume ? { starting_after: 1 } : {}) };
  const source = row.get == null ? await sdk.responses.create(request) : await sdk.responses.retrieve(id, params);
  const options = { responseId: id, request, retrievalInclude: row.get };
  if (row.fallback) options.retrieveStored = key => sdk.responses.retrieve(key, { include: row.get });
  let result = 'accepted';
  try {
    const response = row.events === null ? reader.readResponseResource(source, options) :
      await reader.readResponseTerminal(source, { ...options, cursor });
    assert.equal(response.id, id);
    assert.equal(response.status, row.response.status);
  } catch (error) {
    assert.ok(error instanceof reader.ResponseStreamProtocolError, name + ': ' + error);
    assert.equal(error.response_id, id);
    result = error.message;
  }
  results[name] = [result, cursor.sequence_number ?? null, cursor.terminal, calls];
}
console.log(JSON.stringify({ sdk: 'node-' + version, results }));

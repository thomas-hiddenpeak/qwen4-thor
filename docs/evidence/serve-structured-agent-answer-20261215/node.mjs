import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { pathToFileURL } from 'node:url';

const [pkg, module] = process.argv.slice(2);
const { default: OpenAI } = await import(pathToFileURL(resolve(pkg, 'index.mjs')));
const reader = await import(pathToFileURL(module));
const { version } = JSON.parse(readFileSync(resolve(pkg, 'package.json')));
const cases = {};
for (const [name, row] of Object.entries(JSON.parse(readFileSync(0, 'utf8')))) {
  const calls = [];
  const sdk = new OpenAI({
    apiKey: 'fixture', baseURL: 'https://q4t.invalid/v1', maxRetries: 0,
    fetch: async (url, init) => {
      const target = new URL(url);
      assert.equal(target.host, 'q4t.invalid');
      assert.equal(target.search, '');
      calls.push(init.method);
      if (init.method === 'POST') {
        assert.deepEqual(calls, ['POST']);
        assert.equal(target.pathname, '/v1/responses');
        assert.deepEqual(JSON.parse(init.body), row.request);
        return new Response(row.stream, { headers: { 'content-type': 'text/event-stream' } });
      }
      assert.deepEqual(calls, ['POST', 'GET']);
      assert.equal(target.pathname, '/v1/responses/' + row.id);
      return new Response(row.saved, { headers: { 'content-type': 'application/json' } });
    },
  });
  const cursor = row.after >= 0 ? new reader.ResponseStreamCursor(row.id, row.after) : new reader.ResponseStreamCursor();
  const stream = await sdk.responses.create(row.request);
  try {
    const item = await reader.readResponseTerminal(stream, {
      request: row.request, cursor, retrieveStored: id => row.raw ?
        sdk.responses.retrieve(id).asResponse().then(r => r.json()) : sdk.responses.retrieve(id),
    });
    const result = [item.status, item.id, calls, cursor?.sequence_number];
    if (reader.responseClientCalls) {
      result.push(reader.responseClientCalls(item, { request: row.request }).map(c => c.call_id));
    }
    if (reader.responseStructuredText && row.request.text) {
      result.push(reader.responseStructuredText(item, { request: row.request }));
    }
    cases[name] = { node: result };
  } catch (exc) {
    if (!(exc instanceof reader.ResponseStreamProtocolError)) throw exc;
    cases[name] = { node: ['rejected', exc.response_id, calls, cursor?.sequence_number] };
  }
}
console.log(JSON.stringify({ version, cases }));

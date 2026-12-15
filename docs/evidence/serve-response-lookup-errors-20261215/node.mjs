import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { pathToFileURL } from 'node:url';

const [pkg, path] = process.argv.slice(2);
const { default: OpenAI } = await import(pathToFileURL(resolve(pkg, 'index.mjs')));
const reader = await import(pathToFileURL(path));
const version = JSON.parse(readFileSync(resolve(pkg, 'package.json'))).version;
const cases = {};
for (const [name, row] of Object.entries(JSON.parse(readFileSync(0, 'utf8')))) {
  const calls = [];
  const client = new OpenAI({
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
      assert.equal(target.pathname, row.path);
      return new Response(row.body, { status: row.status, headers: { 'content-type': 'application/json' } });
    },
  });
  const cursor = new reader.ResponseStreamCursor();
  const events = await client.responses.create(row.request);
  try {
    await reader.readResponseTerminal(events, {
      cursor, request: row.request, retrieveStored: id => client.responses.retrieve(id),
    });
    assert.fail('Unverified lookup was accepted');
  } catch (exc) {
    const result = { calls, position: cursor.sequence_number, bound: cursor.response_id,
      saw_output: cursor.saw_output, exception: exc.constructor.name };
    if (exc instanceof OpenAI.NotFoundError) {
      Object.assign(result, { status: exc.status, code: exc.code, type: exc.type, param: exc.param,
        body: { error: exc.error } });
    } else {
      assert.ok(exc instanceof reader.ResponseStreamProtocolError, exc);
    }
    cases[name] = { node: result };
  }
}
process.stdout.write(JSON.stringify({ version, cases }));

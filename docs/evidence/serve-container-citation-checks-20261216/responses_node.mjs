import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { pathToFileURL } from 'node:url';
import { resolve } from 'node:path';

const [pkg, source] = process.argv.slice(2);
const { default: OpenAI } = await import(pathToFileURL(resolve(pkg, 'index.mjs')));
const reader = await import(pathToFileURL(resolve(source)));
const { version } = JSON.parse(readFileSync(resolve(pkg, 'package.json')));
const cases = {};
for (const [name, row] of Object.entries(JSON.parse(readFileSync(0, 'utf8')))) {
  const rid = row.saved.id;
  const calls = [];
  const sdk = new OpenAI({ apiKey: 'fixture', baseURL: 'https://q4t.invalid/v1', maxRetries: 0,
    fetch: async (url, init) => {
      const target = new URL(url);
      assert.equal(target.host, 'q4t.invalid');
      calls.push(init.method);
      if (init.method === 'GET') {
        assert.equal(target.pathname, '/v1/responses/' + rid);
        return Response.json(row.saved);
      }
      assert.equal(init.method, 'POST');
      assert.equal(target.pathname, '/v1/responses');
      assert.deepEqual(JSON.parse(init.body), row.request);
      return new Response(row.stream, { headers: { 'content-type': 'text/event-stream' } });
    } });
  const cursor = new reader.ResponseStreamCursor(rid, null);
  const options = ['json', 'sse'].includes(row.mode) ? { request: row.request } : {};
  let ok = false;
  try {
    const reply = ['json', 'legacy'].includes(row.mode) ?
      reader.readResponseResource(await sdk.responses.retrieve(rid), options) :
      await reader.readResponseTerminal(await sdk.responses.create(row.request), {
        ...options, cursor, retrieveStored: id => sdk.responses.retrieve(id),
      });
    assert.equal(reply.id, rid);
    assert.equal(reply.status, row.saved.status);
    const part = reply.output.find(x => x.type === 'message').content[0];
    const expected = row.saved.output.find(x => x.type === 'message').content[0];
    assert.equal(part.text, expected.text);
    assert.deepEqual(part.annotations, expected.annotations);
    ok = true;
  } catch (error) {
    if (!(error instanceof reader.ResponseStreamProtocolError)) throw error;
    assert.equal(error.response_id, rid);
  }
  cases[name] = { ok, calls, position: cursor.sequence_number };
}
process.stdout.write(JSON.stringify({ version, cases }));

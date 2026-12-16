import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { pathToFileURL } from 'node:url';
import { resolve } from 'node:path';

const [dir, installation, version] = process.argv.slice(2);
const reader = await import(pathToFileURL(resolve(dir, 'stream_client.mjs')));
const { default: OpenAI } = await import(pathToFileURL(resolve(installation, 'index.mjs')));
assert.equal(JSON.parse(readFileSync(resolve(installation, 'package.json'))).version, version);

const result = {};
for (const [name, { id, request, start, wire, resource }] of Object.entries(JSON.parse(readFileSync(0, 'utf8')))) {
  let count = 0;
  const sdk = new OpenAI({ apiKey: 'fixture', baseURL: 'https://q4t.invalid/v1', maxRetries: 0,
    fetch: async (url, init) => {
      const target = new URL(url);
      assert.equal(target.host, 'q4t.invalid');
      assert.equal(init.method, 'GET');
      assert.equal(target.pathname, '/v1/responses/' + id);
      const stream = target.searchParams.get('stream') === 'true';
      assert.equal(stream, !count && wire != null);
      count++;
      if (!stream) return Response.json(resource);
      assert.equal(target.searchParams.get('starting_after'), start == null ? null : String(start));
      return new Response(wire, { headers: { 'content-type': 'text/event-stream' } });
    } });
  const cursor = wire == null ? null : new reader.ResponseStreamCursor(id, start ?? undefined);
  try {
    let answer;
    if (!cursor) answer = reader.readResponseResource(await sdk.responses.retrieve(id), { request });
    else {
      const options = { stream: true, ...(start == null ? {} : { starting_after: start }) };
      const events = await sdk.responses.retrieve(id, options);
      answer = await reader.readResponseTerminal(events, { cursor, request, retrieveStored: k => sdk.responses.retrieve(k) });
    }
    assert.equal(answer.id, id);
    assert.equal(answer.status, 'completed');
    result[name] = ['accept', cursor?.sequence_number ?? null, count];
  } catch (e) {
    if (!(e instanceof reader.ResponseStreamProtocolError)) throw e;
    assert.equal(e.response_id, id);
    result[name] = ['reject', cursor?.sequence_number ?? null, count, e.message];
  }
  assert.equal(count, name.startsWith('stored-') ? 2 : 1);
}
console.log(JSON.stringify({ sdk: 'node-' + version, result }));

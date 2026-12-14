import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { pathToFileURL } from 'node:url';
import { resolve } from 'node:path';
import { loadSdk } from '../../../tools/serve_protocol/sdk.mjs';

const [dir, installation, version] = process.argv.slice(2);
const reader = await import(pathToFileURL(resolve(dir, 'stream_client.mjs')));
const { OpenAI } = loadSdk(installation, version);
const result = {};
for (const [name, row] of Object.entries(JSON.parse(readFileSync(0, 'utf8')))) {
  const { id, request, start } = row;
  const calls = [];
  const cursor = new reader.ResponseStreamCursor(id, start);
  const sdk = new OpenAI({ apiKey: 'fixture', baseURL: 'https://q4t.invalid/v1', maxRetries: 0,
    fetch: async (url, init) => {
      const target = new URL(url);
      assert.equal(target.host, 'q4t.invalid');
      const stream = target.searchParams.get('stream') === 'true';
      if (row.mode === 'create') {
        assert.equal(init.method, 'POST');
        assert.equal(target.pathname, '/v1/responses');
        assert.deepEqual(JSON.parse(init.body), request);
      } else {
        assert.equal(init.method, 'GET');
        assert.equal(target.pathname, '/v1/responses/' + id);
        assert.deepEqual([...target.searchParams].filter(([k]) => k.startsWith('include')).map(([, v]) => v), row.include);
      }
      assert.equal(target.searchParams.get('starting_after'), stream && start !== null ? String(start) : null);
      calls.push(stream);
      return new Response(stream ? row.stream : row.raw,
        { headers: { 'content-type': stream ? 'text/event-stream' : 'application/json' } });
    } });
  let ok;
  try {
    let item;
    if (row.mode === 'create') {
      const response = await sdk.responses.create(request);
      item = reader.readResponseResource(response, { request });
      assert.equal(item, response);
    } else if (row.mode === 'direct') {
      const response = await sdk.responses.retrieve(id, { include: row.include });
      item = reader.readResponseResource(response, { request, retrievalInclude: row.include });
      assert.equal(item, response);
    } else {
      const opts = start === null ? {} : { starting_after: start };
      const events = await sdk.responses.retrieve(id, { stream: true, include: row.include, ...opts });
      item = await reader.readResponseTerminal(events, { request, cursor, retrieveStored: key => sdk.responses.retrieve(key, { include: row.include }) });
    }
    assert.equal(item.id, id);
    assert.equal(item.status, 'completed');
    if (row.valid) {
      assert.deepEqual(item.output.map(t => t.type), row.types);
      if (row.answer !== null) assert.equal(item.output.at(-1).content[0].text, row.answer);
    }
    ok = true;
  } catch (error) {
    assert.ok(error instanceof reader.ResponseStreamProtocolError, name + ': ' + error);
    assert.equal(error.response_id, id);
    ok = false;
  }
  assert.deepEqual(calls, { create: [false], direct: [false], stream: [true], lookup: [true, false] }[row.mode], name);
  result[name] = [ok, cursor.sequence_number];
}
console.log(JSON.stringify({ sdk: 'node-' + version, result }));

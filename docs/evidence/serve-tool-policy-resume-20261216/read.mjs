import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { pathToFileURL } from 'node:url';
import { resolve } from 'node:path';

const [dir, installation, version] = process.argv.slice(2);
const reader = await import(pathToFileURL(resolve(dir, 'stream_client.mjs')));
const { default: OpenAI } = await import(pathToFileURL(resolve(installation, 'index.mjs')));
assert.equal(JSON.parse(readFileSync(resolve(installation, 'package.json'))).version, version);
const result = {};
for (const [name, row] of Object.entries(JSON.parse(readFileSync(0, 'utf8')))) {
  const { id, request, start } = row;
  const calls = [];
  const cursor = new reader.ResponseStreamCursor(id, row.initial ? null : start);
  const sdk = new OpenAI({ apiKey: 'fixture', baseURL: 'https://q4t.invalid/v1', maxRetries: 0,
    fetch: async (url, init) => {
      const target = new URL(url);
      assert.equal(target.host, 'q4t.invalid');
      assert.equal(init.method, 'GET');
      assert.equal(target.pathname, '/v1/responses/' + id);
      const stream = target.searchParams.get('stream') === 'true';
      const prefix = row.initial && !calls.length;
      assert.equal(target.searchParams.get('starting_after'), stream && !prefix && start !== null ? String(start) : null);
      calls.push(stream);
      return new Response(prefix ? row.prefix : stream ? row.stream : row.raw,
        { headers: { 'content-type': stream ? 'text/event-stream' : 'application/json' } });
    } });
  if (row.initial) {
    const events = await sdk.responses.retrieve(id, { stream: true });
    await assert.rejects(reader.readResponseTerminal(events, { cursor, request: row.initial }), /before a terminal/);
    assert.equal(cursor.sequence_number, 1);
  }
  let ok;
  try {
    let item;
    if (row.mode === 'stored') {
      item = reader.readResponseResource(await sdk.responses.retrieve(id), { request });
    } else {
      const opts = start === null ? {} : { starting_after: start };
      const events = await sdk.responses.retrieve(id, { stream: true, ...opts });
      item = await reader.readResponseTerminal(events, { request, cursor, retrieveStored: key => sdk.responses.retrieve(key) });
    }
    assert.equal(item.id, id);
    assert.equal(item.status, 'completed');
    if (name === 'resume-release-direct') assert.equal(item.output.at(-1).call_id, 'call_direct');
    ok = true;
  } catch (error) {
    assert.ok(error instanceof reader.ResponseStreamProtocolError, name + ': ' + error);
    assert.match(error.message, /tool/i);
    assert.equal(error.response_id, id);
    ok = false;
  }
  assert.deepEqual(calls, { stored: [false], stream: [true], lookup: [true, false], resume: [true, true] }[row.mode], name);
  result[name] = [ok, cursor.sequence_number];
}
console.log(JSON.stringify({ sdk: 'node-' + version, result }));

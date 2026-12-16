import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { pathToFileURL } from 'node:url';
import { resolve } from 'node:path';

const [dir, phase, mode, installation, version] = process.argv.slice(2);
const reader = await import(pathToFileURL(resolve(dir, 'stream_client.mjs')));
const { default: OpenAI } = await import(pathToFileURL(resolve(installation, 'index.mjs')));
assert.equal(JSON.parse(readFileSync(resolve(installation, 'package.json'))).version, version);
const Cursor = reader.ResponseStreamCursor;
const writer = phase === 'write', signed = mode === 'signed';
// Public fixture material for the test only.
const auth = { key: Uint8Array.from({ length: 32 }, (_, i) => i), scope: '团队/fixture/flow' };
const result = {};
for (const [name, row] of Object.entries(JSON.parse(readFileSync(0, 'utf8')))) {
  const { id, request, start } = row;
  const calls = [];
  const sdk = new OpenAI({ apiKey: 'fixture', baseURL: 'https://q4t.invalid/v1', maxRetries: 0,
    fetch: async (url, init) => {
      const target = new URL(url);
      assert.equal(target.host, 'q4t.invalid');
      assert.equal(init.method, 'GET');
      assert.equal(target.pathname, '/v1/responses/' + id);
      assert.equal(target.searchParams.get('stream'), 'true');
      assert.equal(target.searchParams.get('starting_after'), writer ? null : String(start));
      calls.push('GET');
      return new Response(row.wire, { headers: { 'content-type': 'text/event-stream' } });
    } });
  const restore = token => Cursor.fromCheckpoint(token, { ...auth, responseId: id });
  if (writer) {
    const cursor = new Cursor(id);
    const events = await sdk.responses.retrieve(id, { stream: true });
    await assert.rejects(reader.readResponseTerminal(events, { cursor, request }), /before a terminal/);
    assert.equal(cursor.sequence_number, start);
    result[name] = [cursor.sequence_number, signed ? cursor.checkpoint(auth) : null];
  } else {
    const cursor = signed ? restore(row.token) : new Cursor(id, start);
    assert.equal(cursor.sequence_number, start);
    const events = await sdk.responses.retrieve(id, { stream: true, starting_after: cursor.sequence_number });
    const retrieveStored = key => sdk.responses.retrieve(key);
    let item;
    try {
      item = await reader.readResponseTerminal(events, { request, cursor, retrieveStored });
    } catch (error) {
      assert.ok(signed && error instanceof reader.ResponseStreamProtocolError);
      assert.equal(error.response_id, id);
      assert.equal(cursor.checkpoint(auth), row.token);
      assert.equal(cursor.terminal, false);
      result[name] = ['reject', cursor.sequence_number, error.message];
    }
    if (item) {
      assert.equal(item.id, id);
      assert.equal(item.status, 'completed');
      if (name === 'resume-release-direct') assert.equal(item.output.at(-1).call_id, 'call_direct');
      if (signed) {
        const done = restore(cursor.checkpoint(auth));
        assert.equal(done.terminal, true);
        await assert.rejects(reader.readResponseTerminal([], { request, cursor: done, retrieveStored }), /after terminal/);
      }
      result[name] = ['accept', cursor.sequence_number, signed ? 'closed' : 'numeric'];
    }
  }
  assert.deepEqual(calls, ['GET']);
}
console.log(JSON.stringify({ sdk: 'node-' + version, result }));

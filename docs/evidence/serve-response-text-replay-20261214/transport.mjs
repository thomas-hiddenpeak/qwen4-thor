import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { loadSdk } from '../../../tools/serve_protocol/sdk.mjs';
import { readResponseTerminal, ResponseStreamCursor, ResponseStreamProtocolError }
  from '../../../tools/serve_responses/stream_client.mjs';

const { OpenAI } = loadSdk(...process.argv.slice(2));
const result = {};
for (const [name, row] of Object.entries(JSON.parse(readFileSync(0, 'utf8')))) {
  const { id, start, request } = row;
  const calls = [];
  const cursor = new ResponseStreamCursor(id, start);
  const sdk = new OpenAI({ apiKey: 'fixture', baseURL: 'https://q4t.invalid/v1', maxRetries: 0,
    fetch: async (url, init) => {
      const target = new URL(url);
      assert.equal(target.host, 'q4t.invalid');
      assert.equal(init.method, 'GET');
      assert.equal(target.pathname, '/v1/responses/' + id);
      const stream = target.searchParams.get('stream') === 'true';
      assert.equal(target.searchParams.get('starting_after'), stream && start !== null ? String(start) : null);
      calls.push(stream);
      return new Response(stream ? row.wire : row.lookup,
        { headers: { 'content-type': stream ? 'text/event-stream' : 'application/json' } });
    } });
  try {
    const options = start === null ? {} : { starting_after: start };
    const events = await sdk.responses.retrieve(id, { stream: true, ...options });
    const item = await readResponseTerminal(events, { request, cursor, retrieveStored: key => sdk.responses.retrieve(key) });
    assert.equal(item.id, id);
    assert.equal(item.status, 'completed');
    assert.equal(item.output[0].content[0][row.field], row.text);
    assert.equal(row.valid, true, name);
    result[name] = true;
  } catch (error) {
    assert.ok(!row.valid && error instanceof ResponseStreamProtocolError, name + ': ' + error);
    assert.equal(error.response_id, id);
    result[name] = false;
  }
  assert.equal(cursor.sequence_number, row.checkpoint, name);
  assert.deepEqual(calls, row.lookup ? [true, false] : [true]);
}
console.log(JSON.stringify(result));

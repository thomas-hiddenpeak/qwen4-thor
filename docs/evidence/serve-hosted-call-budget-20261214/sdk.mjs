import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { loadSdk } from '../../../tools/serve_protocol/sdk.mjs';
import { readResponseResource, readResponseTerminal, ResponseStreamCursor,
  ResponseStreamProtocolError } from '../../../tools/serve_responses/stream_client.mjs';

const { OpenAI } = loadSdk(...process.argv.slice(2));
const results = {};
for (const [name, row] of Object.entries(JSON.parse(readFileSync(0, 'utf8')))) {
  const { id, valid, request, start } = row;
  const cursor = new ResponseStreamCursor(id, start);
  const calls = [];
  const sdk = new OpenAI({ apiKey: 'fixture', baseURL: 'https://q4t.invalid/v1', maxRetries: 0,
    fetch: async (url, init) => {
      const target = new URL(url);
      assert.equal(target.host, 'q4t.invalid');
      assert.equal(init.method, 'GET');
      assert.equal(target.pathname, '/v1/responses/' + id);
      const stream = target.searchParams.get('stream') === 'true';
      assert.equal(target.searchParams.get('starting_after'), stream && start !== null ? String(start) : null);
      calls.push(stream);
      return new Response(calls.length === 2 ? row.lookup : row.wire,
        { headers: { 'content-type': stream ? 'text/event-stream' : 'application/json' } });
    } });
  try {
    let result;
    if (row.stream) {
      const opts = start === null ? {} : { starting_after: start };
      const events = await sdk.responses.retrieve(id, { stream: true, ...opts });
      result = await readResponseTerminal(events, { cursor, request, retrieveStored: key => sdk.responses.retrieve(key) });
    } else {
      const item = await sdk.responses.retrieve(id);
      result = readResponseResource(item, { responseId: id, request });
      assert.equal(item, result);
    }
    assert.equal(valid, true, name);
    assert.equal(result.id, id);
    assert.equal(result.status, row.status);
    assert.deepEqual(result.output.filter(it => ['function_call', 'custom_tool_call'].includes(it.type))
      .map(it => it.call_id), row.calls);
    results[name] = true;
  } catch (error) {
    assert.ok(!valid && error instanceof ResponseStreamProtocolError, name + ': ' + error);
    assert.equal(error.response_id, id);
    results[name] = false;
  }
  if (!valid && row.stream) assert.ok(cursor.sequence_number < row.last);
  assert.deepEqual(calls, row.lookup ? [true, false] : [row.stream]);
}
console.log(JSON.stringify(results));

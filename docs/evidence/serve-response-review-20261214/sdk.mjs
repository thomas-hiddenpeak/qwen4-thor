import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { loadSdk } from '../../../tools/serve_protocol/sdk.mjs';
import { readResponseResource, readResponseTerminal, ResponseStreamCursor,
  ResponseStreamProtocolError } from '../../../tools/serve_responses/stream_client.mjs';

const { OpenAI } = loadSdk(...process.argv.slice(2));
const rows = JSON.parse(readFileSync(0, 'utf8'));
const verdicts = {};
const calls = [];
for (const [name, row] of Object.entries(rows)) {
  const { identifier, options, valid } = row;
  const cursor = new ResponseStreamCursor(identifier);
  const stream = Boolean(row.events);
  const request = { model: 'qwen3.8-flash-next', input: 'offline', stream, ...options };
  const sdk = new OpenAI({ apiKey: 'fixture', baseURL: 'https://q4t.invalid/v1', maxRetries: 0,
    fetch: async (url, init) => {
      const target = new URL(url);
      assert.equal(target.host, 'q4t.invalid');
      if (name === 'background') {
        assert.equal(init.method, 'GET');
        assert.equal(target.pathname, '/v1/responses/' + identifier);
      } else {
        assert.equal(init.method, 'POST');
        assert.equal(target.pathname, '/v1/responses');
        const posted = JSON.parse(init.body);
        for (const key of Object.keys(options)) assert.deepEqual(posted[key], options[key]);
      }
      calls.push(name);
      return new Response(row.wire, { headers: {
        'content-type': stream ? 'text/event-stream' : 'application/json' } });
    } });
  try {
    let result;
    if (name === 'background') {
      result = await readResponseTerminal([], {
        request, cursor, retrieveStored: id => sdk.responses.retrieve(id) });
      assert.equal(readResponseResource(result, { request }), result);
    } else {
      const original = await sdk.responses.create(request);
      result = stream ? await readResponseTerminal(original, { cursor, request })
                      : readResponseResource(original, { request });
      if (!stream) assert.equal(result, original);
    }
    assert.equal(valid, true, name);
    assert.equal(result.id, identifier);
    assert.equal(result.status, row.status);
    assert.deepEqual(result.q4t_moderation_usage, row.usage);
    assert.equal(result.output.length, row.output);
    if (name === 'tool') assert.equal(result.output[0].call_id, row.call_id);
    if (name === 'follow') assert.equal(result.previous_response_id, rows.tool.identifier);
    verdicts[name] = true;
  } catch (error) {
    assert.ok(!valid && error instanceof ResponseStreamProtocolError, name + ': ' + error);
    assert.equal(error.response_id, identifier);
    verdicts[name] = false;
  }
  assert.equal(cursor.sequence_number, stream ? row.events - (valid ? 1 : 2) : null);
}
assert.deepEqual(calls, Object.keys(rows));
console.log(JSON.stringify(verdicts));

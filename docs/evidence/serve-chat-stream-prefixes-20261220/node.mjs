// Exercise the distributed Node entry point with a real SDK and a local Fetch fixture.
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { loadSdk } from '../../../tools/serve_protocol/sdk.mjs';
import { ChatClient, ProtocolError, parseSseWire } from '../../../tools/examples/js/chat_client.mjs';

const { OpenAI } = loadSdk(process.argv[3], process.argv[2]);
const { body, key, capabilities, live, rows } = JSON.parse(readFileSync(0, 'utf8'));
const expected = parseSseWire(Buffer.from(live)).result;
let requests, response;
const api = new ChatClient(OpenAI, { fetchImpl: async (url, init) => {
  requests.push({ url, ...init });
  return new Response(response, { status: 200, headers: { 'content-type': 'text/event-stream' } });
} });
const outcomes = {};
for (const [label, prefix, reply] of rows) {
  requests = [];
  response = Buffer.from(reply);
  const action = api.recoverStoredCompletion(body, { key, capabilities,
    completionId: expected.id, receivedSse: Buffer.from(prefix, 'base64') });
  if (label.startsWith('ok-')) {
    const result = await action;
    for (const k of ['id', 'model', 'created', 'usage', 'choices', 'message', 'finish_reason', 'logprobs']) {
      assert.deepEqual(result[k], expected[k], k);
    }
    assert.equal(result.service_tier, 'default');
    outcomes[label] = 'matched';
  } else {
    await assert.rejects(action, e => e instanceof ProtocolError &&
      (!label.startsWith('conflict-') || e.message.includes('conflicts')), label);
    outcomes[label] = 'rejected';
  }
  assert.equal(requests.length, 1);
  const [request] = requests;
  assert.equal(request.method, 'POST');
  assert.equal(new URL(request.url).pathname, '/v1/chat/completions');
  assert.equal(new Headers(request.headers).get('Idempotency-Key'), key);
  assert.deepEqual(JSON.parse(request.body), { ...body, q4t_replay_only: true });
}
console.log(JSON.stringify(outcomes));

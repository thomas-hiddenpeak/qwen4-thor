// Read captured Chat data with real Node SDKs and a memory-only Fetch.
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { loadSdk } from '../../../tools/serve_protocol/sdk.mjs';
import { ChatClient, ProtocolError, RemoteError, parseSseWire } from '../../../tools/examples/js/chat_client.mjs';

const { OpenAI } = loadSdk(process.argv[3], process.argv[2]);
const { body, key, capabilities, live, saved, rows, replay } = JSON.parse(readFileSync(0, 'utf8'));
const expected = parseSseWire(Buffer.from(live)).result;
const requests = [];
let get, reply;
const api = new ChatClient(OpenAI, { fetchImpl: async (url, init) => {
  requests.push({ url, ...init });
  return get ? Response.json(saved) : new Response(reply, { headers: { 'content-type': 'text/event-stream' } });
} });
const outcomes = {};
for (const [name, raw] of Object.entries(rows)) {
  for (get of [true, false]) {
    const method = get ? 'GET' : 'POST';
    if (name === 'live' && get) continue;
    reply = name === 'live' ? raw : replay;
    requests.length = 0;
    const receivedSse = Buffer.from(name === 'live' ? live : raw);
    let result;
    try {
      const answer = get ? await api.storedCompletion(expected.id, body, { receivedSse })
        : await api.recoverStoredCompletion(body, { key, capabilities, receivedSse });
      for (const field of ['id', 'model', 'created', 'usage', 'choices', 'message', 'finish_reason', 'logprobs'])
        assert.deepEqual(answer[field], expected[field], field);
      result = 'match';
    } catch (e) {
      if (name === 'live' && e instanceof OpenAI.APIError && e.code === 'temporary') result = 'sdk-error';
      else if (e instanceof RemoteError) result = 'remote';
      else if (e instanceof ProtocolError) result = e.message.includes('conflicts') ? 'conflict' : 'invalid';
      else throw e;
    }
    assert.ok(requests.length <= 1);
    for (const req of requests) {
      assert.equal(req.method, method);
      assert.equal(new URL(req.url).pathname, '/v1/chat/completions' + (get ? '/' + expected.id : ''));
      if (!get) {
        assert.equal(new Headers(req.headers).get('Idempotency-Key'), key);
        assert.deepEqual(JSON.parse(req.body), { ...body, q4t_replay_only: true });
      }
    }
    outcomes[method + '/' + name] = [result, requests.length];
  }
}
console.log(JSON.stringify(outcomes));

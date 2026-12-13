import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { loadSdk } from '../../../tools/serve_protocol/sdk.mjs';

const [root, sdk, version] = process.argv.slice(2);
const { ChatClient, ProtocolError } = await import(resolve(root, 'tools/examples/js/chat_client.mjs'));
const { OpenAI } = loadSdk(sdk, version);
const decisions = {};
for (const [name, { body, wire, reports, usage }] of Object.entries(JSON.parse(readFileSync(0, 'utf8')))) {
  let posts = 0;
  const client = new ChatClient(OpenAI, { baseURL: 'http://127.0.0.1/v1', model: body.model,
    fetchImpl: async (_url, init) => {
      posts++;
      assert.equal(init.method, 'POST');
      assert.deepEqual(JSON.parse(init.body), body);
      return new Response(wire, { headers: { 'Content-Type': body.stream ? 'text/event-stream' : 'application/json' } });
    } });
  try {
    const answer = await client.chat(body);
    assert.equal(answer.raw.toString('utf8'), wire);
    if (reports) {
      assert.deepEqual(answer.moderation, reports);
      assert.deepEqual(answer.q4t_moderation_usage, usage);
    }
    decisions[name] = 'accepted';
  } catch (error) {
    assert.ok(error instanceof ProtocolError, String(error));
    assert.equal(error.capture.length, 1);
    assert.equal(error.capture[0].raw.toString('utf8'), wire);
    assert.equal(error.capture[0].automatic_retry, false);
    decisions[name] = 'rejected';
  }
  assert.equal(posts, 1);
}
process.stdout.write(JSON.stringify(decisions));

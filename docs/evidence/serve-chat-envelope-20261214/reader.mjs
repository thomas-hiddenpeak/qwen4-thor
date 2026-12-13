import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { ChatClient } from '../../../tools/examples/js/chat_client.mjs';
import { loadSdk } from '../../../tools/serve_protocol/sdk.mjs';

const { OpenAI } = loadSdk(process.argv[2], process.argv[3]);
const rows = JSON.parse(readFileSync(0, 'utf8'));
const result = {};
for (const [name, { body, mime, wire }] of Object.entries(rows)) {
  let posts = 0;
  const api = new ChatClient(OpenAI, { baseURL: 'http://127.0.0.1/v1', model: body.model,
    fetchImpl: async (_url, init) => {
      posts++;
      assert.equal(init.method, 'POST');
      assert.deepEqual(JSON.parse(init.body), body);
      return new Response(wire, { headers: { 'Content-Type': mime } });
    } });
  const value = await api.chat(body);
  assert.equal(posts, 1);
  assert.equal(value.raw.toString('utf8'), wire);
  result[name] = [value.created, value.service_tier];
}
process.stdout.write(JSON.stringify(result));

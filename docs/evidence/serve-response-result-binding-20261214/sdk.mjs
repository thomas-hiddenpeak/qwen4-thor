import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { loadSdk } from '../../../tools/serve_protocol/sdk.mjs';
import { readResponseResource, readResponseTerminal } from '../../../tools/serve_responses/stream_client.mjs';

const { OpenAI } = loadSdk(...process.argv.slice(2));
const results = {};
const rows = JSON.parse(readFileSync(0, 'utf8'));
const seen = [];
for (const [key, { body, wire }] of Object.entries(rows)) {
  const sdk = new OpenAI({
    apiKey: 'fixture', baseURL: 'https://q4t.invalid/v1', maxRetries: 0,
    fetch: async (url, init) => {
      assert.equal(String(url), 'https://q4t.invalid/v1/responses');
      assert.equal(init.method, 'POST');
      assert.deepEqual(JSON.parse(init.body), body);
      seen.push(key);
      const media = body.stream ? 'text/event-stream' : 'application/json';
      return new Response(wire, { headers: { 'content-type': media } });
    },
  });
  const value = await sdk.responses.create(body);
  const response = body.stream ? await readResponseTerminal(value, { request: body })
    : readResponseResource(value, { request: body });
  assert.equal(response.status, 'completed');
  assert.equal(response.output.length, 1);
  const [item] = response.output;
  results[key] = item.type === 'function_call' ? item.call_id : JSON.parse(item.content[0].text);
}
assert.deepEqual(seen, Object.keys(rows));
console.log(JSON.stringify(results));

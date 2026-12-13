import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { gunzipSync } from 'node:zlib';
import { loadSdk } from '../../../tools/serve_protocol/sdk.mjs';
import { parseJsonWire, appendFinal } from '../../../tools/examples/js/chat_client.mjs';

const fixture = new URL('./http.json.gz', import.meta.url);
const captured = JSON.parse(gunzipSync(readFileSync(fixture)));
const wire = JSON.parse(captured.write.response);
const variant = structuredClone(wire);
variant.choices[0].message.tool_calls = null;

const [directory, version] = process.argv.slice(2);
const { OpenAI } = loadSdk(directory, version);
const sent = [];
const client = new OpenAI({
  apiKey: 'fixture', baseURL: 'http://fixture.invalid/v1', maxRetries: 0,
  fetch: async (_url, init) => {
    sent.push(JSON.parse(init.body));
    return new Response(JSON.stringify(variant), {
      status: 200, headers: { 'Content-Type': 'application/json' },
    });
  },
});
const user = { role: 'user', content: '录音中的业务是什么？' };
const answer = await client.chat.completions.create({ model: wire.model, messages: [user] });
const value = parseJsonWire(Buffer.from(JSON.stringify(answer))).result;
assert.equal(value.message.tool_calls, null);
const messages = [...appendFinal([user], value), user];
await client.chat.completions.create({ model: wire.model, messages });
assert.equal(sent.length, 2);
assert.deepEqual(sent[1].messages[1], wire.choices[0].message);
console.log(JSON.stringify({
  sdk: 'node-' + version, source: wire.id, content: value.message.content,
  exposed_null: true, next_omits: true, transport: 'recorded HTTP via SDK',
}));

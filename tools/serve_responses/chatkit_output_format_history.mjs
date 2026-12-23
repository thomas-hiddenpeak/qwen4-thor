// Read the browser messages and their constrained Responses after a service restart.
import assert from 'node:assert/strict';
import {createHash} from 'node:crypto';
import {loadSdk} from '../serve_protocol/sdk.mjs';

let input = '';
for await (const chunk of process.stdin) {
  input += chunk;
  assert.ok(Buffer.byteLength(input) <= 16384);
}
const plan = JSON.parse(input);
const base = new URL(plan.base);
assert.equal(base.protocol, 'https:');
assert.equal(base.hostname, '127.0.0.1');
const {OpenAI, version} = loadSdk(plan.sdk);
assert.equal(version, '7.47.0');
const client = apiKey => new OpenAI({apiKey, baseURL: base.href, maxRetries: 0, timeout: 45000});
const owner = client(plan.key);
const peer = client(plan.other);
const digest = value => createHash('sha256').update(value).digest('hex');
const rows = [];
for (const old of plan.histories) {
  const items = (await owner.beta.chatkit.threads.listItems(old.thread, {order: 'asc'})).data;
  const message = items.find(item => item.id === old.item);
  assert.equal(message?.type, 'chatkit.assistant_message');
  const text = message.content.map(part => part.text).join('');
  assert.equal(digest(text), old.content);
  assert.deepEqual(JSON.parse(text), old.text);
  const stored = await owner.responses.retrieve(old.response);
  assert.equal(stored.id, old.response);
  assert.equal(stored.status, 'completed');
  assert.equal(stored.output_text, text);
  assert.deepEqual(stored.text.format, {
    type: 'json_schema', schema: old.schema, name: 'agent_output', strict: true});
  await assert.rejects(peer.beta.chatkit.threads.retrieve(old.thread), error => error.status === 404);
  await assert.rejects(peer.responses.retrieve(old.response), error => error.status === 404);
  rows.push({thread: old.thread, item: message.id, response: stored.id, content: digest(text),
    schema: stored.text.format.schema, peer_thread: 404, peer_response: 404});
}
assert.equal(rows.length, 2);
assert.notEqual(rows[0].response, rows[1].response);
assert.notDeepEqual(rows[0].schema, rows[1].schema);
const chat = await owner.chat.completions.create({model: plan.model, temperature: 0, max_tokens: 16,
  chat_template_kwargs: {enable_thinking: false}, messages: [{role: 'user',
    content: 'Compute 17 plus 25. Reply only with the number.'}]});
assert.equal(chat.choices[0].message.content.trim(), '42');
process.stdout.write(JSON.stringify({sdk: version, rows, fresh_chat: '42'}));

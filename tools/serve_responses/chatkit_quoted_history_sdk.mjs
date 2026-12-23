// Reopen the light service's actual history and append a newer quoted record.
import assert from 'node:assert/strict';
import {createHash} from 'node:crypto';
import {readFileSync} from 'node:fs';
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
const client = apiKey => new OpenAI({apiKey, baseURL: base.href, maxRetries: 0, timeout: 90000});
const owner = client(plan.key), peer = client(plan.other);
const digest = bytes => createHash('sha256').update(bytes).digest('hex');
const old = plan.previous;
const source = readFileSync(plan.record_path);
assert.equal(digest(source), plan.record_sha256);
const {publication_revision: revision, desired} = JSON.parse(source).publication;
assert.ok(Number.isSafeInteger(revision) && revision > old.revision && typeof desired === 'string');
const quote = JSON.stringify({revision, desired});
const list = async () => (await owner.beta.chatkit.threads.listItems(old.thread, {order: 'asc'})).data
  .filter(i => ['chatkit.user_message', 'chatkit.assistant_message'].includes(i.type));
const original = await list();
assert.deepEqual(original.map(i => i.id), old.visible);
assert.equal(original[0].content.length, 1);
assert.equal(original[0].content[0].type, 'quoted_text');
assert.equal(digest(original[0].content[0].text), old.quote_sha256);
assert.deepEqual(JSON.parse(original[1].content.map(c => c.text).join('')), {revision: old.revision});
await assert.rejects(peer.beta.chatkit.threads.retrieve(old.thread), error => error.status === 404);
const restored = [];
for (const row of old.responses) {
  const response = await owner.responses.retrieve(row.id);
  assert.equal(response.id, row.id);
  assert.equal(response.status, 'completed');
  assert.equal(response.text.format.strict, true);
  assert.equal(response.text.format.name, 'agent_output');
  assert.deepEqual(response.text.format.schema.properties, {revision: {type: 'integer'}});
  const items = response.output.filter(i => i.type === 'message' && i.role === 'assistant');
  assert.equal(items.length, 1);
  assert.equal(items[0].id, row.assistant);
  assert.equal(digest(response.output_text), row.text_sha256);
  assert.deepEqual(JSON.parse(response.output_text), {revision: old.revision});
  await assert.rejects(peer.responses.retrieve(row.id), error => error.status === 404);
  restored.push({id: row.id, assistant: row.assistant, text_sha256: row.text_sha256, denied: 404});
}
assert.equal(restored.length, 3);
assert.equal(new Set(restored.map(r => r.id)).size, 3);
const grant = await owner.beta.chatkit.sessions.create({user: old.user, workflow: {id: old.workflow}});
assert.ok(grant.id && grant.id !== old.previous_grant);
const request = (type, params) => fetch(base.href + '/chatkit', {method: 'POST',
  headers: {Authorization: 'Bearer ' + grant.client_secret, 'Content-Type': 'application/json'},
  body: JSON.stringify({type, params}), signal: AbortSignal.timeout(90000)});
const message = {content: [], attachments: [], inference_options: {}};
const malformed = await request('threads.add_user_message', {thread_id: old.thread,
  input: {...message, quoted_text: 7}});
assert.equal(malformed.status, 400);
await malformed.arrayBuffer();
const reply = await request('threads.add_user_message', {thread_id: old.thread,
  input: {...message, quoted_text: quote}});
assert.equal(reply.status, 200);
assert.match(reply.headers.get('content-type'), /text\/event-stream/);
const wire = await reply.text();
const events = wire.split(/\r?\n/).filter(line => line.startsWith('data: '))
  .map(line => JSON.parse(line.slice(6)));
assert.ok(!events.some(e => e.type === 'error'));
const done = events.filter(e => e.type === 'thread.item.done').map(e => e.item);
const users = done.filter(i => i.type === 'user_message');
const answers = done.filter(i => i.type === 'assistant_message');
assert.equal(users.length, 1);
assert.equal(answers.length, 1);
assert.deepEqual(users[0].content, []);
assert.equal(users[0].quoted_text, quote);
const text = answers[0].content.map(part => part.text).join('');
const visible = await list();
assert.deepEqual(visible.map(i => i.id), [...old.visible, users[0].id, answers[0].id]);
assert.deepEqual(visible[2].content, [{type: 'quoted_text', text: quote}]);
assert.equal(visible[3].content.map(c => c.text).join(''), text);
assert.equal((await owner.beta.chatkit.sessions.cancel(grant.id)).status, 'cancelled');
const denied = await request('threads.get_by_id', {thread_id: old.thread});
assert.equal(denied.status, 401);
await denied.arrayBuffer();
const chat = await owner.chat.completions.create({model: plan.model, temperature: 0, max_tokens: 16,
  chat_template_kwargs: {enable_thinking: false},
  messages: [{role: 'user', content: 'Compute 17 plus 25. Reply only with the number.'}]});
const fresh = chat.choices[0].message.content.trim();
assert.equal(fresh, '42');
process.stdout.write(JSON.stringify({sdk: version, thread: old.thread, grant: grant.id, restored,
  source_sha256: digest(source), expected_revision: revision, quote_sha256: digest(quote),
  user: users[0].id, assistant: answers[0].id, text, events: events.length,
  sse_sha256: digest(wire), visible: visible.map(i => i.id), prior_thread_denied: 404,
  malformed: 400, revoked: 401, fresh_chat: fresh}));

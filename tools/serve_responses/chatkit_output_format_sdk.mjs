// Verify the output schemas of two issued browser sessions against a real release record.
import assert from 'node:assert/strict';
import {createHash} from 'node:crypto';
import {readFileSync} from 'node:fs';
import {loadSdk} from '../serve_protocol/sdk.mjs';

let input = '';
for await (const data of process.stdin) {
  input += data;
  assert.ok(Buffer.byteLength(input) <= 16384);
}
const plan = JSON.parse(input);
const base = new URL(plan.base);
assert.equal(base.protocol, 'https:');
assert.equal(base.hostname, '127.0.0.1');
const {OpenAI, version} = loadSdk(plan.sdk);
assert.equal(version, '7.47.0');
const client = key => new OpenAI({apiKey: key, baseURL: base.href,
  maxRetries: 0, timeout: 90000});
const owner = client(plan.key), peer = client(plan.other);
const agents = owner.beta.agents, browser = owner.beta.chatkit;
const hash = data => createHash('sha256').update(data).digest('hex');
const record = readFileSync(new URL(
  '../../docs/evidence/serve-chatkit-registered-mcp-20261202/delivery.json', import.meta.url));
assert.equal(hash(record), plan.record_sha256);
const {publication_revision: revision, desired} = JSON.parse(record).publication;
assert.ok(Number.isSafeInteger(revision) && typeof desired === 'string');
const prompt = 'Read this published service record, and return only the single field required by the registered schema. ' +
  JSON.stringify({revision, desired});
const format = (field, type) => ({type: 'json_schema', schema: {
  type: 'object', properties: {[field]: {type}}, required: [field], additionalProperties: false}});
const oldText = {verbosity: 'low', format: format('revision', 'integer')};
const newText = {verbosity: 'low', format: format('desired', 'string')};
const registration = await agents.create({model: plan.model, text: oldText, reasoning: {effort: 'none'}});
assert.deepEqual(registration.text, oldText);
const issue = () => browser.sessions.create({user: 'release-reviewer', workflow: {id: registration.id}});
const retained = await issue();
const changed = await agents.update(registration.id, {text: newText});
assert.deepEqual(changed.text, newText);
const fresh = await issue();
const request = {type: 'threads.create', params: {input: {attachments: [], inference_options: {},
  content: [{type: 'input_text', text: prompt}]}}};

async function answer(grant, expected) {
  const reply = await fetch(base.href + '/chatkit', {method: 'POST',
    headers: {Authorization: 'Bearer ' + grant.client_secret, 'Content-Type': 'application/json'},
    body: JSON.stringify(request), signal: AbortSignal.timeout(90000)});
  assert.equal(reply.status, 200);
  assert.match(reply.headers.get('content-type'), /text\/event-stream/);
  const wire = await reply.text();
  const events = wire.split(/\r?\n/).filter(line => line.startsWith('data: '))
    .map(line => JSON.parse(line.slice(6)));
  assert.ok(!events.some(event => event.type === 'error'));
  const thread = events.find(event => event.type === 'thread.created')?.thread.id;
  const messages = events.filter(event => event.type === 'thread.item.done' &&
    event.item.type === 'assistant_message').map(event => event.item);
  assert.ok(thread);
  assert.equal(messages.length, 1);
  const [message] = messages;
  const text = message.content.map(content => content.text).join('');
  assert.deepEqual(JSON.parse(text), expected);
  const items = (await browser.threads.listItems(thread, {order: 'asc'})).data;
  const stored = items.find(item => item.id === message.id);
  assert.equal(stored?.content.map(content => content.text).join(''), text);
  await assert.rejects(peer.beta.chatkit.threads.retrieve(thread), error => error.status === 404);
  return {session: grant.id, thread, message: message.id, text, events: events.length,
    sse_sha256: hash(wire), stored_text_sha256: hash(text), peer_status: 404};
}
const oldReply = await answer(retained, {revision});
const newReply = await answer(fresh, {desired});
assert.notEqual(oldReply.thread, newReply.thread);
assert.notEqual(oldReply.session, newReply.session);
await assert.rejects(owner.responses.create({model: plan.model, input: prompt, text: oldText}),
  error => error.status === 400 && error.param === 'text.format.name');
const chat = await owner.chat.completions.create({model: plan.model, temperature: 0, max_tokens: 16,
  chat_template_kwargs: {enable_thinking: false}, messages: [{role: 'user',
    content: 'Compute 17 plus 25. Reply only with the number.'}]});
assert.equal(chat.choices[0].message.content.trim(), '42');
process.stdout.write(JSON.stringify({sdk: version, record_sha256: hash(record), agent: registration.id,
  old: oldReply, current: newReply, raw_missing_name: 400, fresh_chat: '42'}));

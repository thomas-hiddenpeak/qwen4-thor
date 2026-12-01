// Exercise browser-selected project records, empty follow-ups and durable retry.
import assert from 'node:assert/strict';
import {createHash} from 'node:crypto';
import {readFileSync} from 'node:fs';
import {loadSdk} from '../serve_protocol/sdk.mjs';

let raw = '';
for await (const chunk of process.stdin) {
  raw += chunk;
  assert.ok(Buffer.byteLength(raw) <= 16384);
}
const plan = JSON.parse(raw);
const base = new URL(plan.base);
assert.equal(base.protocol, 'https:');
assert.equal(base.hostname, '127.0.0.1');
const {OpenAI, version} = loadSdk(plan.sdk);
assert.equal(version, '7.47.0');
const client = key => new OpenAI({baseURL: base.href, apiKey: key,
  maxRetries: 0, timeout: 90000});
const owner = client(plan.key), peer = client(plan.other);
const digest = text => createHash('sha256').update(text).digest('hex');
const source = readFileSync(new URL(
  '../../docs/evidence/serve-chatkit-registered-mcp-20261202/delivery.json', import.meta.url));
assert.equal(digest(source), plan.record_sha256);
const {publication_revision: revision, desired} = JSON.parse(source).publication;
assert.ok(Number.isSafeInteger(revision) && typeof desired === 'string');
const quote = JSON.stringify({revision, desired});
const registration = await owner.beta.agents.create({
  model: plan.model,
  instructions: 'You read deployment records. Return the integer revision from the quoted record. ' +
    'An empty follow-up asks for the same revision from the conversation.',
  reasoning: {effort: 'none'},
  text: {verbosity: 'low', format: {type: 'json_schema', schema: {type: 'object',
    properties: {revision: {type: 'integer'}}, required: ['revision'], additionalProperties: false}}}
});
const grant = await owner.beta.chatkit.sessions.create({user: 'release-reader',
  workflow: {id: registration.id}, rate_limits: {max_requests_per_1_minute: 30}});
async function request(type, params) {
  return fetch(base.href + '/chatkit', {method: 'POST',
    headers: {Authorization: 'Bearer ' + grant.client_secret, 'Content-Type': 'application/json'},
    body: JSON.stringify({type, params}), signal: AbortSignal.timeout(90000)});
}
async function generate(type, params) {
  const reply = await request(type, params);
  assert.equal(reply.status, 200);
  assert.match(reply.headers.get('content-type'), /text\/event-stream/);
  const wire = await reply.text();
  const events = wire.split(/\r?\n/).filter(line => line.startsWith('data: '))
    .map(line => JSON.parse(line.slice(6)));
  assert.ok(!events.some(e => e.type === 'error'));
  const done = events.filter(e => e.type === 'thread.item.done').map(e => e.item);
  const answers = done.filter(item => item.type === 'assistant_message');
  assert.equal(answers.length, 1);
  const text = answers[0].content.map(part => part.text).join('');
  assert.deepEqual(JSON.parse(text), {revision});
  return {thread: events.find(e => e.type === 'thread.created')?.thread.id,
    user: done.find(item => item.type === 'user_message'), answer: answers[0].id,
    text, events: events.length, sse_sha256: digest(wire)};
}
const empty = {content: [], attachments: [], inference_options: {}};
const first = await generate('threads.create', {input: {...empty, quoted_text: quote}});
assert.ok(first.thread && first.user?.id);
assert.equal(first.user.quoted_text, quote);
assert.deepEqual(first.user.content, []);
const history = async () => (await owner.beta.chatkit.threads.listItems(
  first.thread, {order: 'asc'})).data;
let rows = await history();
assert.deepEqual(rows.find(row => row.id === first.user.id)?.content,
  [{type: 'quoted_text', text: quote}]);
const follow = await generate('threads.add_user_message', {thread_id: first.thread, input: empty});
assert.ok(follow.user?.id && follow.user.id !== first.user.id);
assert.deepEqual(follow.user.content, []);
assert.equal(follow.user.quoted_text ?? null, null);
rows = await history();
assert.deepEqual(rows.find(row => row.id === follow.user.id)?.content, []);
assert.equal(rows.at(-1).id, follow.answer);
const retry = await generate('threads.retry_after_item', {
  thread_id: first.thread, item_id: first.user.id});
assert.notEqual(retry.answer, first.answer);
rows = await history();
const visibleMessages = rows.filter(row =>
  ['chatkit.user_message', 'chatkit.assistant_message'].includes(row.type));
assert.deepEqual(visibleMessages.map(row => row.id), [first.user.id, retry.answer]);
await assert.rejects(peer.beta.chatkit.threads.retrieve(first.thread), error => error.status === 404);
const malformed = await request('threads.create', {input: {...empty, quoted_text: 2}});
assert.equal(malformed.status, 400);
await malformed.arrayBuffer();
const revoked = await owner.beta.chatkit.sessions.cancel(grant.id);
assert.equal(revoked.status, 'cancelled');
const closed = await request('threads.get_by_id', {thread_id: first.thread});
assert.equal(closed.status, 401);
await closed.arrayBuffer();
const chat = await owner.chat.completions.create({model: plan.model, temperature: 0,
  max_tokens: 16, chat_template_kwargs: {enable_thinking: false},
  messages: [{role: 'user', content: 'Compute 17 plus 25. Reply only with the number.'}]});
assert.equal(chat.choices[0].message.content.trim(), '42');
const summary = turn => ({user: turn.user?.id, answer: turn.answer, text: turn.text,
  events: turn.events, sse_sha256: turn.sse_sha256});
process.stdout.write(JSON.stringify({sdk: version, record_sha256: digest(source),
  revision, quote_sha256: digest(quote), thread: first.thread, session: grant.id,
  create: summary(first), append: summary(follow), retry: summary(retry),
  malformed: 400, peer: 404, revoked: 401, fresh_chat: '42'}));

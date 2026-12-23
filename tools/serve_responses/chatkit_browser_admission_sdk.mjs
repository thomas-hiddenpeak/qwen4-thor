// Exercise the signed browser endpoint and read the persisted state with the official SDK.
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
const client = key => new OpenAI({baseURL: base.href, apiKey: key, maxRetries: 0, timeout: 90000});
const owner = client(plan.key);
const digest = bytes => createHash('sha256').update(bytes).digest('hex');
const rows = JSON.parse(readFileSync(new URL('../../tests/fixtures/chatkit_browser_requests.json', import.meta.url)));
const record = readFileSync(new URL(
  '../../docs/evidence/serve-chatkit-registered-mcp-20261202/delivery.json', import.meta.url));
assert.equal(digest(record), plan.record_sha256);
const {publication_revision: revision} = JSON.parse(record).publication;
assert.ok(Number.isSafeInteger(revision));
const agent = await owner.beta.agents.create({
  model: plan.model, reasoning: {effort: 'none'},
  instructions: 'Read the deployment record quoted by the user. Return its integer revision in the revision field.',
  text: {verbosity: 'low', format: {type: 'json_schema', schema: {type: 'object',
    properties: {revision: {type: 'integer'}}, required: ['revision'], additionalProperties: false}}}
});
const session = await owner.beta.chatkit.sessions.create({user: 'release-reader',
  workflow: {id: agent.id}, rate_limits: {max_requests_per_1_minute: 65}});
async function send(type, params, top = {}) {
  return fetch(base.href + '/chatkit', {method: 'POST',
    headers: {Authorization: 'Bearer ' + session.client_secret, 'Content-Type': 'application/json'},
    body: JSON.stringify({type, params, ...top}), signal: AbortSignal.timeout(90000)});
}
async function rejected(type, params, top, status, param) {
  const response = await send(type, params, top);
  assert.equal(response.status, status, type);
  const {error} = await response.json();
  assert.ok(error.code);
  if (param) assert.equal(error.param, param, type);
  return {status: response.status, code: error.code, param: error.param};
}
const create = await send('threads.create', {input: {content: [], attachments: [],
  inference_options: {}, quoted_text: JSON.stringify({revision})}}, {metadata: {source: 'acceptance'}});
assert.equal(create.status, 200);
assert.match(create.headers.get('content-type'), /text\/event-stream/);
const events = (await create.text()).split(/\r?\n/).filter(line => line.startsWith('data: '))
  .map(line => JSON.parse(line.slice(6)));
assert.ok(!events.some(e => e.type === 'error'));
const thread = events.find(e => e.type === 'thread.created').thread.id;
const assistant = events.filter(e => e.type === 'thread.item.done' && e.item.type === 'assistant_message');
assert.equal(assistant.length, 1);
assert.deepEqual(JSON.parse(assistant[0].item.content.map(p => p.text).join('')), {revision});
const history = async () => (await owner.beta.chatkit.threads.listItems(thread, {order: 'asc'})).data;
const original = await owner.beta.chatkit.threads.retrieve(thread);
const items = await history();
assert.equal(items.length, 2);
const results = {};
for (const [name, row] of Object.entries(rows)) {
  const params = {...row.invalid};
  if (params.thread_id === 'cthr_test') params.thread_id = thread;
  results[name] = await rejected(name, params, {}, 400, row.param);
}
for (const [name, metadata] of [['threads.update', []], ['threads.delete', null]]) {
  const params = name === 'threads.update' ? {thread_id: thread, title: 'uncommitted'} : {thread_id: thread};
  await rejected(name, params, {metadata}, 400, 'metadata');
}
assert.deepEqual(await owner.beta.chatkit.threads.retrieve(thread), original);
assert.deepEqual(await history(), items);
const nullResult = await rejected('threads.add_client_tool_output', {thread_id: thread, result: null}, {}, 409);
const unknown = await rejected('threads.get_by_id', {thread_id: 'cthr_missing'}, {}, 404);
const title = 'Accepted project record';
const updated = await send('threads.update', {thread_id: thread, title},
  {metadata: {source: {requests: [2]}}, extension: true});
assert.equal(updated.status, 200);
const renamed = await updated.json();
assert.equal(renamed.title, title);
assert.equal(renamed.id, thread);
assert.deepEqual(renamed.items, {data: [], has_more: false});
assert.deepEqual(renamed.metadata, {});
assert.equal((await owner.beta.chatkit.threads.retrieve(thread)).title, title);
assert.deepEqual(await history(), items);
await assert.rejects(client(plan.other).beta.chatkit.threads.retrieve(thread), error => error.status === 404);
assert.equal((await owner.beta.chatkit.sessions.cancel(session.id)).status, 'cancelled');
const revoked = await rejected('threads.get_by_id', {thread_id: thread}, {}, 401);
const chat = await owner.chat.completions.create({model: plan.model, temperature: 0, max_tokens: 16,
  chat_template_kwargs: {enable_thinking: false},
  messages: [{role: 'user', content: 'Compute 17 plus 25. Reply only with the number.'}]});
assert.equal(chat.choices[0].message.content.trim(), '42');
process.stdout.write(JSON.stringify({sdk: version, record_sha256: digest(record), revision, thread,
  session: session.id, original_title: original.title, new_title: title, original_items: items.map(i => i.id),
  unchanged_after_rejections: true, rejected: results, invalid_metadata: 2, null_result: nullResult,
  unknown, peer: 404, revoked, fresh_chat: '42', sse_events: events.length}));

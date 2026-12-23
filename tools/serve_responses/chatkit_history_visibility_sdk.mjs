// Replay a real stored project conversation alongside an invalid historical header.
import assert from 'node:assert/strict';
import {createHash} from 'node:crypto';
import {appendFileSync, mkdirSync, writeFileSync} from 'node:fs';
import {join} from 'node:path';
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
mkdirSync(plan.out, {mode: 0o700});
const calls = [];
const sha = bytes => createHash('sha256').update(bytes).digest('hex');
async function transport(input, options) {
  const url = new URL(input.url ?? input);
  assert.equal(url.origin, base.origin);
  assert.ok(url.pathname.startsWith('/v1/') && calls.length < 24);
  const response = await fetch(input, options);
  const trace = response.headers.get('x-request-id');
  assert.match(trace, /^req-[a-f0-9]{32}$/);
  const row = {method: options?.method ?? input.method ?? 'GET', path: url.pathname, query: url.search,
    status: response.status, trace};
  // Session creation returns a bearer secret. Keep its status and request ID.
  if (url.pathname !== '/v1/chatkit/sessions') {
    const raw = Buffer.from(await response.clone().arrayBuffer());
    assert.ok(raw.length > 0 && raw.length <= 1024 * 1024);
    row.file = String(calls.length + 1).padStart(2, '0') + '.wire';
    row.sha256 = sha(raw);
    writeFileSync(join(plan.out, row.file), raw, {flag: 'wx', mode: 0o600});
  }
  calls.push(row);
  appendFileSync(join(plan.out, 'calls.jsonl'), JSON.stringify(row) + '\n', {mode: 0o600});
  return response;
}
const {OpenAI, version} = loadSdk(plan.sdk);
const sdk = apiKey => new OpenAI({baseURL: plan.base, apiKey, maxRetries: 0,
  timeout: 60000, fetch: transport});
const owner = sdk(plan.key), peer = sdk(plan.other);
function session(user, window) {
  return owner.beta.chatkit.sessions.create({user, workflow: {id: plan.workflow},
    chatkit_configuration: {history: {enabled: true, recent_threads: window}},
    rate_limits: {max_requests_per_1_minute: 60}});
}
const reader = await session(plan.reader, 1);
const narrow = await session(plan.archive_user, 1);
const wide = await session(plan.archive_user, 2);
async function browser(ticket, type, params, status = 200) {
  const response = await transport(plan.base + '/chatkit', {method: 'POST',
    headers: {Authorization: 'Bearer ' + ticket.client_secret,
      'Content-Type': 'application/json'}, body: JSON.stringify({type, params}),
    signal: AbortSignal.timeout(60000)});
  assert.equal(response.status, status, type);
  if (!response.headers.get('content-type')?.includes('text/event-stream')) {
    return response.json();
  }
  const text = await response.text();
  const events = text.split(/\r?\n/).filter(line => line.startsWith('data: '))
    .map(line => JSON.parse(line.slice(6)));
  assert.ok(events.length && events.every(event => event.type !== 'error'));
  return events;
}
const get = (ticket, id, status) =>
  browser(ticket, 'threads.get_by_id', {thread_id: id}, status);
const list = (ticket, status) => browser(ticket, 'threads.list', {}, status);
const ids = page => page.data.map(row => row.id);
const invalid = error => error.status === 503 && error.code === 'chatkit_thread_invalid';
const threads = owner.beta.chatkit.threads;
assert.deepEqual(ids(await threads.list({user: plan.reader})), [plan.thread]);
await assert.rejects(threads.list({user: plan.archive_user}), invalid);
await assert.rejects(threads.list(), invalid);
assert.deepEqual(ids(await list(reader)), [plan.thread]);
assert.equal((await get(reader, plan.thread)).id, plan.thread);
assert.equal((await get(reader, plan.older, 404)).error.code, 'object_not_found');
assert.deepEqual(ids(await threads.listItems(plan.thread, {order: 'asc'})), plan.items);
assert.deepEqual(ids(await list(narrow)), [plan.newer]);
assert.equal((await get(narrow, plan.newer)).id, plan.newer);
assert.equal((await get(narrow, plan.older, 404)).error.code, 'object_not_found');
assert.equal((await list(wide, 503)).error.code, 'chatkit_thread_invalid');
assert.equal((await get(wide, plan.older, 503)).error.code, 'chatkit_thread_invalid');
assert.equal((await get(wide, plan.newer)).id, plan.newer);
await assert.rejects(peer.beta.chatkit.threads.retrieve(plan.thread),
  error => error.status === 404 && error.code === 'object_not_found');
assert.equal((await get(wide, plan.thread, 404)).error.code, 'object_not_found');

const events = await browser(reader, 'threads.add_user_message', {thread_id: plan.thread,
  input: {content: [{type: 'input_text',
    text: 'What was the publication revision of the project record already in this thread?'}],
    attachments: [], inference_options: {}}});
const done = events.filter(event => event.type === 'thread.item.done').map(event => event.item);
const replies = done.filter(item => item.type === 'assistant_message');
assert.equal(replies.length, 1);
const answer = JSON.parse(replies[0].content.map(part => part.text).join(''));
assert.deepEqual(answer, {revision: plan.revision});
const finalItems = ids(await threads.listItems(plan.thread, {order: 'asc'}));
assert.deepEqual(finalItems, [...plan.items, ...done.map(item => item.id)]);
const chat = await peer.chat.completions.create({model: plan.model, temperature: 0,
  max_tokens: 16, chat_template_kwargs: {enable_thinking: false},
  messages: [{role: 'user', content: 'Compute 17 plus 25. Reply only with the number.'}]});
const ordinary = chat.choices[0].message.content.trim();
assert.equal(ordinary, '42');
assert.equal(calls.length, 21);
assert.equal(new Set(calls.map(row => row.trace)).size, calls.length);
process.stdout.write(JSON.stringify({sdk: version, thread: plan.thread, items: finalItems,
  prior_items: plan.items, answer, ordinary, calls}));

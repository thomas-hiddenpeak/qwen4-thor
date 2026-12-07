// Continue a stored project conversation with the same browser credentials after recovery.
import assert from 'node:assert/strict';
import {createHash} from 'node:crypto';
import {mkdirSync, writeFileSync} from 'node:fs';
import {join} from 'node:path';
import {loadSdk} from '../serve_protocol/sdk.mjs';

let input = '';
for await (const chunk of process.stdin) {
  input += chunk;
  assert.ok(Buffer.byteLength(input) <= 24576);
}
const plan = JSON.parse(input);
const origin = new URL(plan.base);
assert.equal(origin.hostname, '127.0.0.1');
assert.equal(origin.protocol, 'http:');
assert.ok(['primary', 'fallback'].includes(plan.phase));
const first = plan.phase === 'primary';
const fixture = plan.fixture;
const original = fixture.items;
assert.equal(new Set(original).size, 4);
const before = first ? original : plan.expected_items;
assert.deepEqual(before.slice(0, 4), original);
assert.equal(before.length, first ? 4 : 6);
mkdirSync(plan.dir, {mode: 0o700});

const requests = [];
let operation = null;
async function at(name, action) {
  assert.equal(operation, null);
  operation = name;
  try {
    return await action();
  } finally {
    operation = null;
  }
}
async function transport(input, options) {
  const url = new URL(input.url ?? input);
  assert.equal(url.origin, origin.origin);
  assert.ok(operation && url.pathname.startsWith('/v1/') && requests.length < 14);
  const response = await fetch(input, options);
  const id = response.headers.get('x-request-id');
  assert.match(id, /^req-[0-9a-f]{32}$/);
  const row = {action: operation, id, path: url.pathname, query: url.search,
    status: response.status, file: null};
  if (url.pathname !== '/v1/chatkit/sessions') {
    const bytes = Buffer.from(await response.clone().arrayBuffer());
    assert.ok(bytes.length > 0 && bytes.length <= 1024 * 1024);
    for (const value of ['client_secret', 'cksec_', 'ck_q4t', plan.key, plan.other]) {
      assert.ok(!bytes.includes(value));
    }
    row.file = String(requests.length + 1).padStart(2, '0') + '.wire';
    row.sha256 = createHash('sha256').update(bytes).digest('hex');
    writeFileSync(join(plan.dir, row.file), bytes, {flag: 'wx', mode: 0o600});
  }
  requests.push(row);
  return response;
}
const {OpenAI, version} = loadSdk(plan.sdk);
const client = apiKey => new OpenAI({baseURL: plan.base, apiKey, fetch: transport,
  timeout: 60000, maxRetries: 0});
const owner = client(plan.key), peer = client(plan.other);
const threads = owner.beta.chatkit.threads;
const grants = first ? {} : plan.grant;
if (first) {
  for (const [name, user, recent] of [
    ['reader', fixture.reader, 1], ['narrow', fixture.archive_user, 1],
    ['wide', fixture.archive_user, 2],
  ]) {
    const session = await at('grant.' + name, () => owner.beta.chatkit.sessions.create({
      user, workflow: {id: fixture.workflow},
      chatkit_configuration: {history: {enabled: true, recent_threads: recent}},
      rate_limits: {max_requests_per_1_minute: 60},
    }));
    assert.equal(typeof session.id, 'string');
    assert.ok(session.client_secret.length >= 32);
    grants[name] = {id: session.id, token: session.client_secret};
  }
}
const sessions = Object.fromEntries(Object.entries(grants).map(([key, grant]) => [key, grant.id]));
assert.equal(new Set(Object.values(sessions)).size, 3);
const receipt = {thread: fixture.thread, revision: fixture.revision, original_items: original, sessions};
if (!first) assert.deepEqual(receipt, plan.prior);
const ids = page => page.data.map(row => row.id);
async function browser(action, name, type, params, expected = 200) {
  const response = await at(action, () => transport(plan.base + '/chatkit', {
    method: 'POST', headers: {Authorization: 'Bearer ' + grants[name].token,
      'Content-Type': 'application/json'},
    body: JSON.stringify({type, params}), signal: AbortSignal.timeout(65000),
  }));
  assert.equal(response.status, expected, action);
  if (!response.headers.get('content-type').includes('text/event-stream')) return response.json();
  const events = (await response.text()).split(/\r?\n/).filter(line => line.startsWith('data: '))
    .map(line => JSON.parse(line.slice(6)));
  assert.ok(events.length && !events.some(event => event.type === 'error'));
  return events;
}
const get = (label, grant, id, status = 200) =>
  browser(label, grant, 'threads.get_by_id', {thread_id: id}, status);
const page = await at('management.list_reader', () => threads.list({user: fixture.reader}));
assert.deepEqual(ids(page), [fixture.thread]);
const reader = await get('reader.get_own', 'reader', fixture.thread);
assert.equal(reader.id, fixture.thread);
assert.deepEqual(ids(reader.items), before);
assert.equal((await get('archive.narrow_get_old', 'narrow', fixture.older, 404)).error.code,
  'object_not_found');
assert.equal((await browser('archive.wide_list', 'wide', 'threads.list', {}, 503)).error.code,
  'chatkit_thread_invalid');
assert.equal((await get('archive.wide_get_old', 'wide', fixture.older, 503)).error.code,
  'chatkit_thread_invalid');
assert.equal((await get('archive.wide_get_recent', 'wide', fixture.newer)).id, fixture.newer);
const items = () => threads.listItems(fixture.thread, {order: 'asc'});
assert.deepEqual(ids(await at('reader.before_items', items)), before);
await assert.rejects(at('peer.get_foreign', () => peer.beta.chatkit.threads.retrieve(fixture.thread)),
  error => error.status === 404 && error.code === 'object_not_found');
const events = await browser('reader.continue', 'reader', 'threads.add_user_message',
  {thread_id: fixture.thread, input: {attachments: [], inference_options: {},
    content: [{type: 'input_text',
      text: 'What was the publication revision of the project record already in this thread?'}]}});
const done = events.filter(e => e.type === 'thread.item.done').map(e => e.item);
assert.deepEqual(done.map(item => item.type), ['user_message', 'assistant_message']);
const answer = JSON.parse(done[1].content.map(item => item.text).join(''));
assert.deepEqual(answer, {revision: fixture.revision});
const after = ids(await at('reader.after_items', items));
assert.deepEqual(after, [...before, ...done.map(item => item.id)]);
assert.equal(new Set(after).size, after.length);
const stream = await at('peer.chat', () => peer.chat.completions.create({model: plan.model,
  stream: true, temperature: 0, max_tokens: 16, chat_template_kwargs: {enable_thinking: false},
  messages: [{role: 'user', content: 'Compute 17 plus 25. Reply only with the number.'}]}));
let ordinary = '';
const ends = [];
for await (const part of stream) {
  for (const choice of part.choices) {
    ordinary += choice.delta.content ?? '';
    if (choice.finish_reason) ends.push(choice.finish_reason);
  }
}
assert.equal(ordinary.trim(), '42');
assert.deepEqual(ends, ['stop']);
assert.equal(requests.length, first ? 14 : 11);
assert.equal(new Set(requests.map(row => row.id)).size, requests.length);
const details = {before_items: before, after_items: after, answer, ordinary: ordinary.trim(),
  finish: ends[0], decisions: Object.fromEntries(requests.map(row => [row.action, row.status]))};
process.stdout.write(JSON.stringify({phase: plan.phase, sdk: version, receipt, details, requests,
  ...(first ? {grant: grants} : {})}));

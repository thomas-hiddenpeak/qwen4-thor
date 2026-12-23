// Check browser thread image domains through an owner-deployed workflow.
import assert from 'node:assert/strict';
import {createHash} from 'node:crypto';
import {mkdirSync, readFileSync, writeFileSync} from 'node:fs';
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
const sha = bytes => createHash('sha256').update(bytes).digest('hex');
const receipt = readFileSync(plan.release);
assert.equal(sha(receipt), plan.release_sha256);
const {publication_revision: revision, desired} = JSON.parse(receipt).publication;
const calls = [], wire = [];
mkdirSync(plan.out, {mode: 0o700});
async function transport(input, options) {
  const url = new URL(input.url ?? input);
  assert.equal(url.origin, base.origin);
  assert.ok(url.pathname.startsWith('/v1/') && calls.length < 24);
  const response = await fetch(input, options);
  const trace = response.headers.get('x-request-id');
  assert.match(trace, /^req-[a-f0-9]{32}$/);
  calls.push({path: url.pathname, status: response.status, trace});
  return response;
}
const {OpenAI, version} = loadSdk(plan.sdk);
const client = apiKey => new OpenAI({baseURL: plan.base, apiKey, maxRetries: 0,
  timeout: 60000, fetch: transport});
const owner = client(plan.key), peer = client(plan.other);
const initial = ['static.example.test'];
const rotated = ['media.example.test', 'static.example.test'];
const actions = {
  rotate: "text({allowed_image_domains:['media.example.test','static.example.test']})",
  copy: "text({allowed_image_domains:actionContext.thread.allowed_image_domains})",
  invalid: "text({title:'Discard',allowed_image_domains:[42]})",
  empty: "text({allowed_image_domains:[]})",
  clear: "text({allowed_image_domains:null})"
};
const file = await owner.files.create({purpose: 'user_data', file: new File(
  [JSON.stringify({actions, allowed_image_domains: initial})], 'image-domains.json', {type: 'application/json'})});
const workflow = await owner.beta.agents.create({model: plan.model, reasoning: {effort: 'none'},
  instructions: 'Answer from the project release record in the conversation. Return its integer publication revision.',
  text: {verbosity: 'low', format: {type: 'json_schema', schema: {type: 'object',
    properties: {revision: {type: 'integer'}}, required: ['revision'], additionalProperties: false}}},
  metadata: {q4t_chatkit_actions_file: file.id}});
const session = user => owner.beta.chatkit.sessions.create({user, workflow: {id: workflow.id},
  chatkit_configuration: {automatic_thread_titling: {enabled: false}},
  rate_limits: {max_requests_per_1_minute: 60}});
const reader = await session('release-reader'), other = await session('second-reader');
async function browser(type, params, status = 200, ticket = reader) {
  const response = await transport(plan.base + '/chatkit', {method: 'POST', headers: {
    Authorization: 'Bearer ' + ticket.client_secret, 'Content-Type': 'application/json'},
    body: JSON.stringify({type, params}), signal: AbortSignal.timeout(60000)});
  const raw = Buffer.from(await response.arrayBuffer());
  assert.ok(raw.length && raw.length <= 1024 * 1024);
  const file = String(wire.length + 1).padStart(2, '0') + '-' + type + '.wire';
  writeFileSync(join(plan.out, file), raw, {flag: 'wx', mode: 0o600});
  wire.push({type, status: response.status, file, sha256: sha(raw)});
  assert.equal(response.status, status, type + ' ' + raw.toString().slice(0, 280));
  if (!response.headers.get('content-type')?.includes('text/event-stream')) return JSON.parse(raw);
  const events = raw.toString().split(/\r?\n/).filter(s => s.startsWith('data: '))
    .map(s => JSON.parse(s.slice(6)));
  assert.ok(events.length && events.every(e => e.type !== 'error'), type);
  return events;
}
const message = text => ({content: [{type: 'input_text', text}], attachments: [], inference_options: {}});
const created = await browser('threads.create', {input: message('Read this project record. ' +
  JSON.stringify({publication_revision: revision, desired}))});
const header = created.find(e => e.type === 'thread.created').thread;
assert.deepEqual(header.allowed_image_domains, initial);
const thread = header.id;
const id = {thread_id: thread};
const done = events => events.filter(e => e.type === 'thread.item.done').map(e => e.item);
function answer(items) {
  const replies = items.filter(x => x.type === 'assistant_message');
  assert.equal(replies.length, 1);
  const value = JSON.parse(replies[0].content.map(x => x.text).join(''));
  assert.deepEqual(value, {revision});
  return value;
}
const first = done(created);
const initialAnswer = answer(first);
assert.deepEqual(header.status, {type: 'active'});
const action = (name, streaming = true, status = 200) => browser(
  streaming ? 'threads.custom_action' : 'threads.sync_custom_action',
  {...id, action: {type: name}}, status);
const get = ticket => browser('threads.get_by_id', id, 200, ticket);
assert.deepEqual((await get(reader)).allowed_image_domains, initial);
const listed = await browser('threads.list', {order: 'desc'});
assert.deepEqual(listed.data.find(row => row.id === thread).allowed_image_domains, initial);
const renamed = await browser('threads.update', {...id, title: 'Image gallery'});
assert.deepEqual(renamed.allowed_image_domains, initial);
assert.equal(renamed.title, 'Image gallery');
assert.ok(!Object.hasOwn(await owner.beta.chatkit.threads.retrieve(thread), 'allowed_image_domains'));
const updated = await action('rotate');
assert.deepEqual(updated.map(event => event.type), ['stream_options', 'thread.updated']);
assert.deepEqual(updated[1].thread.allowed_image_domains, rotated);
assert.deepEqual((await action('copy')).map(event => event.type), ['stream_options']);
assert.equal((await action('invalid', false, 502)).error.code, 'chatkit_action_invalid_result');
const retained = await get(reader);
assert.deepEqual(retained.allowed_image_domains, rotated);
assert.equal(retained.title, 'Image gallery');

const sameUser = await session('release-reader');
assert.deepEqual((await get(sameUser)).allowed_image_domains, rotated);
assert.equal((await browser('threads.get_by_id', id, 404, other)).error.code, 'object_not_found');
await assert.rejects(peer.beta.chatkit.threads.retrieve(thread),
  error => error.status === 404 && error.code === 'object_not_found');
assert.deepEqual(await action('empty', false), {});
assert.deepEqual((await get(sameUser)).allowed_image_domains, []);
const cleared = await action('clear');
assert.deepEqual(cleared.map(event => event.type), ['stream_options', 'thread.updated']);
assert.ok(!Object.hasOwn(cleared[1].thread, 'allowed_image_domains'));
assert.deepEqual((await action('clear')).map(event => event.type), ['stream_options']);
assert.ok(!Object.hasOwn(await get(sameUser), 'allowed_image_domains'));

const continued = done(await browser('threads.add_user_message', {...id,
  input: message('What was the publication revision of the project record already in this thread?')}));
const continuedAnswer = answer(continued);
const history = (await browser('items.list', {...id, order: 'asc'})).data;
assert.deepEqual(history, first.concat(continued));
assert.equal(calls.length, 24);
assert.equal(new Set(calls.map(call => call.trace)).size, calls.length);
process.stdout.write(JSON.stringify({sdk: version, thread, item_ids: history.map(item => item.id),
  revision, initialAnswer, continuedAnswer, initial, rotated, cleared: true, peer_status: 404,
  other_user_status: 404, invalid_update: 502, calls, wire}));

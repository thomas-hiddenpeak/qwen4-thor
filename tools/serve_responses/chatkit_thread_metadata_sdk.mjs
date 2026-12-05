// Check signed ChatKit title changes and the separately readable message history.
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
const source = readFileSync(new URL(
  '../../docs/evidence/serve-chat-audio-history-parts-20261205/issued.json', import.meta.url));
const sha = bytes => createHash('sha256').update(bytes).digest('hex');
assert.equal(sha(source), plan.release_sha256);
const {publication_revision: revision, desired} = JSON.parse(source).publication;
const calls = [];
const wire = [];
mkdirSync(plan.out, {mode: 0o700});
async function transport(input, options) {
  const url = new URL(input.url ?? input);
  assert.equal(url.origin, base.origin);
  assert.ok(url.pathname.startsWith('/v1/') && calls.length < 14);
  const response = await fetch(input, options);
  const trace = response.headers.get('x-request-id');
  assert.match(trace, /^req-[a-f0-9]{32}$/);
  calls.push({path: url.pathname, status: response.status, trace});
  return response;
}
const {OpenAI, version} = loadSdk(plan.sdk);
const client = apiKey => new OpenAI({
  baseURL: plan.base, apiKey, maxRetries: 0, timeout: 60000, fetch: transport
});
const owner = client(plan.key);
const actions = {rename: "if (actionContext.streaming) progress('Checking release'); " +
  "text({title:actionContext.action.payload});"};
const file = await owner.files.create({
  purpose: 'user_data', file: new File([JSON.stringify({actions})], 'review.json', {type: 'application/json'})
});
const workflow = await owner.beta.agents.create({
  model: plan.model, reasoning: {effort: 'none'},
  metadata: {q4t_chatkit_actions_file: file.id},
  instructions: 'Read the supplied project release record. Return its integer publication revision.',
  text: {verbosity: 'low', format: {type: 'json_schema', schema: {type: 'object',
    properties: {revision: {type: 'integer'}}, required: ['revision'], additionalProperties: false}}}
});
const session = await owner.beta.chatkit.sessions.create({
  user: 'release-reader', workflow: {id: workflow.id},
  chatkit_configuration: {automatic_thread_titling: {enabled: false}},
  rate_limits: {max_requests_per_1_minute: 40}
});
async function browser(type, params) {
  const response = await transport(plan.base + '/chatkit', {method: 'POST',
    headers: {Authorization: 'Bearer ' + session.client_secret, 'Content-Type': 'application/json'},
    body: JSON.stringify({type, params}), signal: AbortSignal.timeout(60000)});
  const bytes = Buffer.from(await response.arrayBuffer());
  assert.ok(bytes.length > 0 && bytes.length <= 1024 * 1024);
  const filename = String(wire.length + 1).padStart(2, '0') + '-' + type + '.wire';
  writeFileSync(join(plan.out, filename), bytes, {mode: 0o600, flag: 'wx'});
  wire.push({type, file: filename, sha256: sha(bytes)});
  assert.equal(response.status, 200, type);
  if (!response.headers.get('content-type')?.includes('text/event-stream'))
    return JSON.parse(bytes);
  const events = bytes.toString().split(/\r?\n/).filter(line => line.startsWith('data: '))
    .map(line => JSON.parse(line.slice(6)));
  assert.ok(events.length > 0 && !events.some(e => e.type === 'error'), type);
  return events;
}
const empty = {data: [], has_more: false};
const question = 'What is the publication revision of this project record? ' +
  JSON.stringify({publication_revision: revision, desired});
const created = await browser('threads.create', {input: {
  attachments: [], content: [{type: 'input_text', text: question}], inference_options: {}
}});
const header = created.find(e => e.type === 'thread.created').thread;
assert.deepEqual(header.items, empty);
assert.deepEqual(header.metadata, {});
assert.ok(!Object.hasOwn(header, 'title'));
const thread = header.id;
const identity = {thread_id: thread};
const messages = created.filter(e => e.type === 'thread.item.done').map(e => e.item);
assert.deepEqual(messages.map(m => m.type), ['user_message', 'assistant_message']);
assert.deepEqual(JSON.parse(messages[1].content.map(p => p.text).join('')), {revision});
const saved = await browser('threads.get_by_id', identity);
assert.deepEqual(saved.items.data, messages);
assert.equal(saved.items.has_more, false);
assert.ok(!Object.hasOwn(saved.items, 'after'));
const title = 'Reviewed revision ' + revision;
const renamed = await browser('threads.update', {...identity, title});
assert.deepEqual(renamed, {...header, title});
const finalTitle = title + ' from workflow';
const events = await browser('threads.custom_action', {
  ...identity, action: {type: 'rename', payload: finalTitle}
});
assert.deepEqual(events.map(e => e.type), ['stream_options', 'progress_update', 'thread.updated']);
assert.equal(events[1].text, 'Checking release');
const finalHeader = {...header, title: finalTitle};
assert.deepEqual(events[2].thread, finalHeader);
const syncTitle = finalTitle + ' (confirmed)';
const sync = await browser('threads.sync_custom_action', {
  ...identity, action: {type: 'rename', payload: syncTitle}
});
assert.deepEqual(sync, {});
const confirmed = {...finalHeader, title: syncTitle};
const final = await browser('threads.get_by_id', identity);
assert.deepEqual(final, {...confirmed, items: saved.items});
const threads = await browser('threads.list', {});
assert.deepEqual(threads, {data: [confirmed], has_more: false});
const items = await browser('items.list', {...identity, order: 'asc'});
assert.deepEqual(items, final.items);
const managed = await owner.beta.chatkit.threads.listItems(thread, {order: 'asc'});
const ids = messages.map(m => m.id);
assert.deepEqual(managed.data.map(m => m.id), ids);
await assert.rejects(client(plan.other).beta.chatkit.threads.retrieve(thread),
  error => error.status === 404 && error.code === 'object_not_found');
const chat = await owner.chat.completions.create({model: plan.model, temperature: 0, max_tokens: 16,
  chat_template_kwargs: {enable_thinking: false},
  messages: [{role: 'user', content: 'Compute 17 plus 25. Reply only with the number.'}]});
assert.equal(chat.choices[0].message.content.trim(), '42');
assert.equal(calls.length, 14);
assert.equal(new Set(calls.map(c => c.trace)).size, 14);
process.stdout.write(JSON.stringify({sdk: version, release_sha256: sha(source), revision, thread,
  messages: ids, original_items_sha256: sha(JSON.stringify(saved.items)), final_items_sha256: sha(JSON.stringify(final.items)),
  renamed_page: renamed.items, action_page: events[2].thread.items, action_events: events.map(e => e.type),
  sync_result: sync, peer_status: 404, chat: '42', calls, wire}));

// Retain a signed session in memory while the private guardian switches programs.
import assert from 'node:assert/strict';
import {createHash} from 'node:crypto';
import {mkdirSync, readFileSync, writeFileSync} from 'node:fs';
import {join} from 'node:path';
import {loadSdk} from '../serve_protocol/sdk.mjs';

let input = '';
for await (const chunk of process.stdin) { input += chunk; assert.ok(input.length <= 24576); }
const p = JSON.parse(input), host = new URL(p.base);
assert.equal(host.hostname, '127.0.0.1');
assert.equal(host.protocol, 'http:');
const sha = bytes => createHash('sha256').update(bytes).digest('hex');
const release = readFileSync(p.release);
assert.equal(sha(release), p.release_sha256);
const {publication_revision: revision, desired} = JSON.parse(release).publication;
const requests = [];
mkdirSync(p.dir, {mode: 0o700});
async function transport(input, options) {
  const url = new URL(input.url ?? input);
  assert.equal(url.origin, host.origin);
  assert.ok(url.pathname.startsWith('/v1/') && requests.length < 12);
  const response = await fetch(input, options);
  const id = response.headers.get('x-request-id');
  assert.match(id, /^req-[a-f0-9]{32}$/);
  const data = Buffer.from(await response.clone().arrayBuffer());
  assert.ok(data.length && data.length <= 1024 * 1024);
  let file = null;
  if (url.pathname !== '/v1/chatkit/sessions') {
    for (const privateValue of ['client_secret', p.key, p.other, 'cksec_', 'ck_q4t'])
      assert.ok(!data.includes(privateValue));
    file = String(requests.length + 1).padStart(2, '0') + '.wire';
    writeFileSync(join(p.dir, file), data, {flag: 'wx', mode: 0o600});
  }
  requests.push({id, path: url.pathname, status: response.status, file, sha256: sha(data)});
  return response;
}
const {OpenAI, version} = loadSdk(p.sdk);
const api = apiKey => new OpenAI({baseURL: p.base, apiKey, fetch: transport, maxRetries: 0, timeout: 60000});
const owner = api(p.key);
let grant = p.grant;
async function browser(type, params, expected = 200) {
  const response = await transport(p.base + '/chatkit', {method: 'POST',
    headers: {'Content-Type': 'application/json', Authorization: 'Bearer ' + grant},
    body: JSON.stringify({type, params}), signal: AbortSignal.timeout(65000)});
  assert.equal(response.status, expected, type);
  if (!response.headers.get('content-type').includes('text/event-stream')) return response.json();
  const events = (await response.text()).split(/\r?\n/).filter(s => s.startsWith('data: '))
    .map(s => JSON.parse(s.slice(6)));
  assert.ok(events.length && !events.some(e => e.type === 'error'));
  return events;
}
const message = text => ({content: [{type: 'input_text', text}], attachments: [], inference_options: {}});
const locked = {type: 'locked', reason: 'Review required'};
function answer(events) {
  const items = events.filter(e => e.type === 'thread.item.done').map(e => e.item);
  const outputs = items.filter(x => x.type === 'assistant_message');
  assert.equal(outputs.length, 1);
  assert.deepEqual(JSON.parse(outputs[0].content.map(c => c.text).join('')), {revision});
  return items;
}
let receipt = p.prior, details;
if (p.phase === 'primary') {
  const actions = {hold: "text({title:'Review',status:{type:'locked',reason:'Review required'}})",
    reopen: "text({status:{type:'active'}})"};
  const file = await owner.files.create({purpose: 'user_data',
    file: new File([JSON.stringify({actions})], 'review.json', {type: 'application/json'})});
  const agent = await owner.beta.agents.create({model: p.model, reasoning: {effort: 'none'},
    metadata: {q4t_chatkit_actions_file: file.id},
    instructions: 'Return the integer publication revision from the release record in this conversation.',
    text: {verbosity: 'low', format: {type: 'json_schema', schema: {type: 'object',
      properties: {revision: {type: 'integer'}}, required: ['revision'], additionalProperties: false}}}});
  const session = await owner.beta.chatkit.sessions.create({user: 'release-reader',
    workflow: {id: agent.id}, rate_limits: {max_requests_per_1_minute: 50}});
  grant = session.client_secret;
  const created = await browser('threads.create', {input: message('What is the publication revision in ' +
    JSON.stringify({publication_revision: revision, desired}) + '?')});
  const {id: thread} = created.find(e => e.type === 'thread.created').thread;
  const items = answer(created);
  const held = await browser('threads.custom_action', {thread_id: thread, action: {type: 'hold'}});
  assert.deepEqual(held.map(e => e.type), ['stream_options', 'thread.updated']);
  assert.deepEqual(held[1].thread.status, locked);
  assert.equal((await browser('threads.add_user_message', {thread_id: thread,
    input: message('Review')}, 409)).error.code, 'chatkit_thread_locked');
  assert.deepEqual((await owner.beta.chatkit.threads.retrieve(thread)).status, locked);
  receipt = {thread, ids: items.map(x => x.id), revision};
  details = {state: locked, denied: 1, answer: revision};
} else {
  assert.equal(p.phase, 'fallback');
  const {thread, ids} = receipt, id = {thread_id: thread};
  const history = await browser('threads.get_by_id', id);
  assert.deepEqual(history.status, locked);
  assert.deepEqual(history.items.data.map(x => x.id), ids);
  assert.deepEqual((await owner.beta.chatkit.threads.retrieve(thread)).status, locked);
  const items = await owner.beta.chatkit.threads.listItems(thread, {order: 'asc'});
  assert.deepEqual(items.data.map(x => x.id), ids);
  await assert.rejects(api(p.other).beta.chatkit.threads.retrieve(thread),
    e => e.status === 404 && e.code === 'object_not_found');
  details = {state: locked, denied: 0, peer: 404};
  if (p.current_pair) {
    for (const [type, data] of [['threads.add_user_message', {input: message('Review')}],
      ['threads.retry_after_item', {item_id: ids[0]}], ['threads.add_client_tool_output', {result: 'ok'}],
      ['threads.add_structured_input', {item_id: ids[0], input: {}}]]) {
      assert.equal((await browser(type, {...id, ...data}, 409)).error.code, 'chatkit_thread_locked');
      ++details.denied;
    }
    const opened = await browser('threads.custom_action', {...id, action: {type: 'reopen'}});
    assert.deepEqual(opened.map(e => e.type), ['stream_options', 'thread.updated']);
    assert.deepEqual(opened[1].thread.status, {type: 'active'});
    const next = answer(await browser('threads.add_user_message', {...id,
      input: message('Return the publication revision of the project record earlier in this thread.')}));
    const final = await owner.beta.chatkit.threads.listItems(thread, {order: 'asc'});
    assert.deepEqual(final.data.map(x => x.id), ids.concat(next.map(x => x.id)));
    details.resumed_revision = revision;
    details.final_ids = final.data.map(x => x.id);
  }
  const stream = await owner.chat.completions.create({model: p.model, stream: true,
    temperature: 0, max_tokens: 16, chat_template_kwargs: {enable_thinking: false},
    messages: [{role: 'user', content: 'Compute 17 plus 25. Reply only with the number.'}]});
  let text = '';
  const finishes = [];
  for await (const part of stream) for (const choice of part.choices) {
    text += choice.delta.content ?? '';
    if (choice.finish_reason) finishes.push(choice.finish_reason);
  }
  assert.equal(text.trim(), '42');
  assert.deepEqual(finishes, ['stop']);
  Object.assign(details, {ordinary: text.trim(), finish: finishes[0]});
}
assert.equal(requests.length, new Set(requests.map(x => x.id)).size);
process.stdout.write(JSON.stringify({phase: p.phase, sdk: version, receipt, details, requests,
  ...(p.phase === 'primary' ? {grant} : {})}));

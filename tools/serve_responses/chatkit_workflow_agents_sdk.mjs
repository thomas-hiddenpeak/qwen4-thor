// Drive the signed browser workflow over native TLS and read it through the SDK.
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
assert.equal(base.hostname, '127.0.0.1');
assert.equal(base.protocol, 'https:');
const {OpenAI, version} = loadSdk(plan.sdk);
const api = key => new OpenAI({baseURL: base.href, apiKey: key,
  maxRetries: 0, timeout: 90000});
const owner = api(plan.key), peer = api(plan.other);
const sha = value => createHash('sha256').update(value).digest('hex');
const document = readFileSync(new URL(
  '../../docs/evidence/serve-observed-startup-floor-20261202/delivery.json',
  import.meta.url));
assert.equal(sha(document), plan.record_sha256);
const {publication_revision: revision, desired} = JSON.parse(document).publication;
assert.ok(Number.isSafeInteger(revision) && typeof desired === 'string');
const agents = owner.beta.agents, browser = owner.beta.chatkit;
const delegation = {enabled: true, max_concurrent_subagents: 1};
const agent = await agents.create({model: plan.model, service_tier: 'priority',
  multi_agent: delegation, reasoning: {effort: 'none'},
  instructions: 'Use the multi-agent functions for explicit delegation. ' +
    'For the first request, call multi_agent_spawn_agent with name reader, ' +
    'provide the release record and requested field in its task, then call ' +
    'multi_agent_wait_agent on root/reader. For an update, use ' +
    'multi_agent_followup_task on that same child, then wait for its answer. ' +
    'Return only the requested integer. Do not start a second reader.'});
assert.deepEqual(agent.multi_agent, delegation);
const issue = user => browser.sessions.create({user, workflow: {id: agent.id},
  rate_limits: {max_requests_per_1_minute: 30}});
const old = await issue('release-reader');
await agents.update(agent.id, {multi_agent: {enabled: false},
  service_tier: 'default', instructions: 'Read the record and return only the requested field.'});
const fresh = await issue('release-reader');
const stranger = await issue('another-reader');
async function request(grant, type, params) {
  return fetch(base.href + '/chatkit', {method: 'POST',
    headers: {Authorization: 'Bearer ' + grant.client_secret,
      'Content-Type': 'application/json'},
    body: JSON.stringify({type, params}), signal: AbortSignal.timeout(90000)});
}
const message = text => ({content: [{type: 'input_text', text}],
  inference_options: {}, attachments: []});
async function generate(grant, type, params, expected) {
  const reply = await request(grant, type, params);
  assert.equal(reply.status, 200);
  assert.match(reply.headers.get('content-type'), /text\/event-stream/);
  const wire = await reply.text();
  const events = wire.split(/\r?\n/).filter(s => s.startsWith('data: '))
    .map(s => JSON.parse(s.slice(6)));
  assert.ok(!events.some(e => e.type === 'error'), 'browser generation failed');
  const done = events.filter(e => e.type === 'thread.item.done');
  const answers = done.filter(e => e.item.type === 'assistant_message');
  assert.equal(answers.length, 1);
  const answer = answers[0].item;
  const text = answer.content.map(part => part.text).join('');
  assert.equal(text.trim(), String(expected));
  const thread = params.thread_id ??
    events.find(e => e.type === 'thread.created')?.thread.id;
  assert.ok(thread);
  for (const event of events) {
    if (event.item?.type === 'assistant_message') assert.equal(event.item.id, answer.id);
    if (event.update?.type.startsWith('assistant_message.')) {
      assert.equal(event.item_id, answer.id);
    }
    assert.notEqual(event.item?.type, 'client_tool_call');
  }
  const page = (await browser.threads.listItems(thread, {order: 'asc'})).data;
  const messages = page.filter(item => item.type === 'chatkit.assistant_message');
  assert.equal(messages.at(-1)?.id, answer.id);
  assert.equal(messages.at(-1).content.map(part => part.text).join(''), text);
  return {thread, answer: answer.id, user: done.find(e =>
    e.item.type === 'user_message')?.item.id ?? params.item_id,
    text, events: events.length, wire_sha256: sha(wire),
    visible_answers: messages.map(item => item.id)};
}
const record = JSON.stringify({publication_revision: revision, desired});
const first = await generate(old, 'threads.create', {input: message(
  'Delegate to reader: read this release record ' + record +
  ' and report only its publication_revision. Wait for reader and return the number.')}, revision);
const thread = first.thread;
const follow = await generate(old, 'threads.add_user_message', {
  thread_id: thread, input: message('Ask the same root/reader using followup_task ' +
    'to add one to the original publication_revision it read from the record. ' +
    'Wait for its answer and reply only with that integer.')}, revision + 1);
const retry = await generate(old, 'threads.retry_after_item',
  {thread_id: thread, item_id: follow.user}, revision + 1);
assert.deepEqual(retry.visible_answers, [first.answer, retry.answer]);
assert.notEqual(follow.answer, retry.answer);
const ordinary = await generate(fresh, 'threads.add_user_message',
  {thread_id: thread, input: message('Read ' + record +
    ' and return only the value of desired.')}, desired);
assert.deepEqual(ordinary.visible_answers, [first.answer, retry.answer, ordinary.answer]);
await assert.rejects(peer.beta.chatkit.threads.retrieve(thread), e => e.status === 404);
const foreign = await request(stranger, 'threads.get_by_id', {thread_id: thread});
assert.equal(foreign.status, 404);
await foreign.arrayBuffer();
await browser.sessions.cancel(old.id);
const cancelled = await request(old, 'threads.get_by_id', {thread_id: thread});
assert.equal(cancelled.status, 401);
await cancelled.arrayBuffer();
const chat = await owner.chat.completions.create({model: plan.model, temperature: 0,
  max_tokens: 16, chat_template_kwargs: {enable_thinking: false}, messages: [
    {role: 'user', content: 'Compute 17 plus 25. Reply only with the number.'}]});
assert.equal(chat.choices[0].message.content.trim(), '42');
process.stdout.write(JSON.stringify({sdk: version, record_sha256: sha(document),
  first, follow, retry, ordinary, peer: 404, stranger: 404, revoked: 401,
  fresh_chat: '42'}));

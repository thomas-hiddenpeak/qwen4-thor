// Record the same signed browser workflow on both sides of an owned service fault.
// Model-answer grading runs after both phases so an incorrect first answer survives in history.
import assert from 'node:assert/strict';
import { createHash } from 'node:crypto';
import { loadSdk } from '../serve_protocol/sdk.mjs';

let input = '';
for await (const chunk of process.stdin) {
  input += chunk;
  assert.ok(Buffer.byteLength(input) <= 16384);
}
const plan = JSON.parse(input);
assert.ok(['prepare', 'restore'].includes(plan.phase));
const base = new URL(plan.base);
assert.equal(base.protocol, 'https:');
assert.equal(base.hostname, '127.0.0.1');
assert.equal(base.pathname, '/v1');
assert.ok(!base.username && !base.password && !base.search && !base.hash);
const { OpenAI, version } = loadSdk(plan.sdk);
assert.equal(version, '7.47.0');
const owner = new OpenAI({baseURL: base.href, apiKey: plan.key, maxRetries: 0, timeout: 90000});
const agents = owner.beta.agents;
const browser = owner.beta.chatkit;
const guidance = 'When asked for the current UTC minute, read the Current UTC time ' +
  'line in your system instructions. Return only the minute as YYYY-MM-DDTHH:MMZ. ' +
  'If that line is absent, reply only NO_CLOCK. When explicitly asked to delegate, ' +
  'call multi_agent_spawn_agent with name reader and a task containing no numeric date or time. ' +
  'Then call multi_agent_wait_agent with the canonical target root/reader from the spawn result. ' +
  'Do not use list_agents or send any text before the tools finish. Return only the child answer.';
const question = 'What is the current UTC minute? Reply only as YYYY-MM-DDTHH:MMZ when a live time is available, otherwise reply NO_CLOCK. Do not use tools.';
const minute = ms => new Date(ms).toISOString().slice(0, 16) + 'Z';
const digest = bytes => createHash('sha256').update(bytes).digest('hex');

function post(grant, type, params) {
  return fetch(base.href + '/chatkit', {method: 'POST', headers: {
    Authorization: 'Bearer ' + grant.client_secret, 'Content-Type': 'application/json'
  }, body: JSON.stringify({type, params}), signal: AbortSignal.timeout(90000)});
}

async function checkHistory(turn) {
  const history = await browser.threads.listItems(turn.thread, {order: 'asc'});
  const visible = history.data.filter(item => item.type === 'chatkit.assistant_message');
  assert.equal(visible.length, 1);
  assert.equal(visible[0].id, turn.answer_id);
  assert.equal(visible[0].content.map(part => part.text).join(''), turn.wire_answer);
  assert.ok(!JSON.stringify(history.data).includes('Current UTC time: '));
}

async function turn(grant) {
  const start = Date.now();
  const response = await post(grant, 'threads.create', {input: {
    content: [{type: 'input_text', text: question}], inference_options: {}, attachments: []
  }});
  assert.equal(response.status, 200);
  assert.match(response.headers.get('content-type'), /text\/event-stream/);
  const wire = await response.text();
  const end = Date.now();
  const events = wire.split(/\r?\n/).filter(line => line.startsWith('data: '))
    .map(line => JSON.parse(line.slice(6)));
  assert.ok(!events.some(event => event.type === 'error'));
  const created = events.filter(event => event.type === 'thread.created');
  const completed = events.filter(event => event.type === 'thread.item.done' && event.item.type === 'assistant_message');
  assert.equal(created.length, 1);
  assert.equal(completed.length, 1);
  assert.ok(!wire.includes('multi_agent_call') && !wire.includes('Current UTC time: '));
  const item = completed[0].item;
  const observed = {thread: created[0].thread.id, answer_id: item.id,
    wire_answer: item.content.map(part => part.text).join(''), earliest: minute(start),
    latest: minute(end), event_count: events.length, wire_sha256: digest(wire)};
  await checkHistory(observed);
  return observed;
}

async function prepare() {
  const agent = await agents.create({model: plan.model, instructions: guidance,
    reasoning: {effort: 'none'}, experimental: {time_awareness: true},
    multi_agent: {enabled: true, max_concurrent_subagents: 1}});
  assert.equal(agent.experimental.time_awareness, true);
  const issue = () => browser.sessions.create({user: 'clock-reader', workflow: {id: agent.id},
    rate_limits: {max_requests_per_1_minute: 30}});
  const original = await issue();
  const changed = await agents.update(agent.id, {experimental: {time_awareness: false}, multi_agent: {enabled: false}});
  assert.equal(changed.experimental.time_awareness, false);
  const fresh = await issue();
  assert.notEqual(original.id, fresh.id);
  const credentials = grant => ({id: grant.id, client_secret: grant.client_secret});
  return {public: {sdk: version, original_session: original.id, fresh_session: fresh.id,
    workflow: agent.id, first: await turn(original)},
    retained: {original: credentials(original), fresh: credentials(fresh)}};
}

async function revoke(grant, thread) {
  const cancelled = await browser.sessions.cancel(grant.id);
  assert.equal(cancelled.status, 'cancelled');
  const reply = await post(grant, 'threads.get_by_id', {thread_id: thread});
  const status = reply.status;
  await reply.arrayBuffer();
  assert.equal(status, 401);
  return status;
}

async function restore() {
  const {original, fresh} = plan.retained;
  const before = plan.before;
  assert.equal(original.id, before.original_session);
  assert.equal(fresh.id, before.fresh_session);
  await checkHistory(before.first);
  const direct = await turn(original);
  const disabled = await turn(fresh);
  assert.equal(new Set([direct.thread, disabled.thread, before.first.thread]).size, 3);
  return {public: {...before, direct, disabled, original_history_read: true,
    revoked: [await revoke(original, direct.thread), await revoke(fresh, disabled.thread)]}};
}

// The stage driver retains credentials in memory and stores only the public section.
process.stdout.write(JSON.stringify(await (plan.phase === 'prepare' ? prepare() : restore())));

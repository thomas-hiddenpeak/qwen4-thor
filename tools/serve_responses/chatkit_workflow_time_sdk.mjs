// Check UTC visible to a signed workflow and its delegated child through native TLS.
import assert from 'node:assert/strict';
import { createHash } from 'node:crypto';
import { loadSdk } from '../serve_protocol/sdk.mjs';

let input = '';
for await (const chunk of process.stdin) {
  input += chunk;
  assert.ok(Buffer.byteLength(input) <= 16384);
}
const plan = JSON.parse(input);
assert.ok(plan.check === undefined || plan.check === 'light_direct');
const base = new URL(plan.base);
assert.equal(base.protocol, 'https:');
assert.equal(base.hostname, '127.0.0.1');
assert.equal(base.pathname, '/v1');
assert.ok(!base.username && !base.password && !base.search && !base.hash);
const { OpenAI, version } = loadSdk(plan.sdk);
assert.equal(version, '7.47.0');
const owner = new OpenAI({ baseURL: base.href, apiKey: plan.key,
  maxRetries: 0, timeout: 90000 });
const agents = owner.beta.agents;
const browser = owner.beta.chatkit;
const guidance = 'When asked for the current UTC minute, read the Current UTC time ' +
  'line in your system instructions. Return only the minute as YYYY-MM-DDTHH:MMZ. ' +
  'If that line is absent, reply only NO_CLOCK. When explicitly asked to delegate, ' +
  'call multi_agent_spawn_agent with name reader and a task containing no numeric date or time. ' +
  'Then call multi_agent_wait_agent with the canonical target root/reader from the spawn result. ' +
  'Do not use list_agents or send any text before the tools finish. Return only the child answer.';
const agent = await agents.create({ model: plan.model, instructions: guidance,
  reasoning: { effort: 'none' }, experimental: { time_awareness: true },
  multi_agent: { enabled: true, max_concurrent_subagents: 1 } });
assert.equal(agent.experimental.time_awareness, true);
const issue = () => browser.sessions.create({ user: 'clock-reader',
  workflow: { id: agent.id }, rate_limits: { max_requests_per_1_minute: 30 } });
const original = await issue();
const changed = await agents.update(agent.id, { experimental: { time_awareness: false },
  multi_agent: { enabled: false } });
assert.equal(changed.experimental.time_awareness, false);
const fresh = await issue();
assert.notEqual(original.id, fresh.id);
const utcMinute = ms => new Date(ms).toISOString().slice(0, 16) + 'Z';

async function turn(grant, prompt, expectedClock) {
  const start = Date.now();
  const reply = await fetch(base.href + '/chatkit', { method: 'POST',
    headers: { Authorization: 'Bearer ' + grant.client_secret,
      'Content-Type': 'application/json' },
    body: JSON.stringify({ type: 'threads.create', params: { input: {
      content: [{ type: 'input_text', text: prompt }], inference_options: {},
      attachments: [] } } }), signal: AbortSignal.timeout(90000) });
  assert.equal(reply.status, 200);
  assert.match(reply.headers.get('content-type'), /text\/event-stream/);
  const wire = await reply.text();
  const end = Date.now();
  const events = wire.split(/\r?\n/).filter(line => line.startsWith('data: '))
    .map(line => JSON.parse(line.slice(6)));
  assert.ok(!events.some(e => e.type === 'error'), 'browser clock turn failed');
  const created = events.filter(e => e.type === 'thread.created');
  assert.equal(created.length, 1);
  const thread = created[0].thread.id;
  assert.ok(typeof thread === 'string' && thread.length > 0);
  const completed = events.filter(e => e.type === 'thread.item.done' &&
    e.item.type === 'assistant_message').map(e => e.item);
  assert.equal(completed.length, 1);
  const item = completed[0];
  const answer = item.content.map(part => part.text).join('').trim();
  if (expectedClock) {
    assert.match(answer, /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}Z$/);
    assert.ok(utcMinute(start) <= answer && answer <= utcMinute(end),
      'minute outside measured HTTP interval: ' + answer);
  } else {
    assert.equal(answer, 'NO_CLOCK');
  }
  assert.ok(!wire.includes('multi_agent_call') && !wire.includes('Current UTC time: '));
  const history = await browser.threads.listItems(thread, { order: 'asc' });
  const visible = history.data.filter(i => i.type === 'chatkit.assistant_message');
  assert.equal(visible.length, 1);
  assert.equal(visible[0].id, item.id);
  assert.equal(visible[0].content.map(part => part.text).join('').trim(), answer);
  assert.ok(!JSON.stringify(history.data).includes('Current UTC time: '));
  return { thread, answer_id: item.id, answer,
    earliest: utcMinute(start), latest: utcMinute(end), event_count: events.length,
    wire_sha256: createHash('sha256').update(wire).digest('hex') };
}
const question = 'Read the current UTC minute from your own system instructions. ' +
  'Reply only as YYYY-MM-DDTHH:MMZ, or NO_CLOCK if no current time was supplied. ' +
  'Answer directly without using tools.';
const direct = await turn(original, question, true);
const turns = { direct };
if (plan.check === 'light_direct') {
  turns.ordinary = await turn(original,
    'What is the current UTC minute? Reply only as YYYY-MM-DDTHH:MMZ. Do not use tools.', true);
} else {
  turns.child = await turn(original, 'Delegate to reader. Start reader with the task: ' +
    '"Read the current UTC minute from your own system instructions and reply only as YYYY-MM-DDTHH:MMZ." ' +
    'Use only tool calls until the wait on root/reader completes. Then copy only its answer.', true);
  turns.disabled = await turn(fresh, question, false);
}
assert.equal(new Set(Object.values(turns).map(t => t.thread)).size, Object.keys(turns).length);
await browser.sessions.cancel(original.id);
await browser.sessions.cancel(fresh.id);
process.stdout.write(JSON.stringify({ sdk: version, workflow: agent.id,
  original_session: original.id, fresh_session: fresh.id, ...turns }));

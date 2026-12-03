// Exercise fixed input limits and a real expiring request window over native TLS.
import assert from 'node:assert/strict';
import {createHash} from 'node:crypto';
import {writeFileSync} from 'node:fs';
import {join} from 'node:path';
import {setTimeout as delay} from 'node:timers/promises';
import {loadSdk} from '../serve_protocol/sdk.mjs';

let input = '';
for await (const part of process.stdin) {
  input += part;
  assert.ok(Buffer.byteLength(input) <= 16384);
}
const plan = JSON.parse(input);
const base = new URL(plan.base);
assert.equal(base.protocol, 'https:');
assert.equal(base.hostname, '127.0.0.1');
assert.equal(base.pathname, '/v1');
assert.ok(!base.username && !base.password && !base.search && !base.hash);
const {OpenAI, version} = loadSdk(plan.sdk, '7.47.0');
const client = apiKey => new OpenAI({apiKey, baseURL: base.href, maxRetries: 0, timeout: 45000});
const record = {sdk: version, turns: {}, retired: []};
const grants = [];
const question = 'What is 6 times 7? Reply only with the integer.';

async function issue(owner, user) {
  const agent = await owner.beta.agents.create({model: plan.model,
    instructions: 'Answer the question with just the requested integer.',
    reasoning: {effort: 'none'}});
  const grant = await owner.beta.chatkit.sessions.create({user, workflow: {id: agent.id},
    rate_limits: {max_requests_per_1_minute: 12}});
  grants.push({owner, grant});
  return grant;
}
function post(grant, type, params) {
  return fetch(base.href + '/chatkit', {method: 'POST', signal: AbortSignal.timeout(45000),
    headers: {'Authorization': 'Bearer ' + grant.client_secret, 'Content-Type': 'application/json'},
    body: JSON.stringify({type, params})});
}
async function turn(name, owner, grant, text) {
  const reply = await post(grant, 'threads.create', {input: {attachments: [], inference_options: {},
    content: [{type: 'input_text', text}]}});
  const data = Buffer.from(await reply.arrayBuffer());
  assert.equal(reply.status, 200);
  assert.match(reply.headers.get('content-type'), /text\/event-stream/);
  assert.ok(data.length > 0 && data.length < 1048576);
  writeFileSync(join(plan.output, name + '.sse'), data, {flag: 'wx', mode: 0o600});
  const events = data.toString().split(/\r?\n/).filter(line => line.startsWith('data: '))
    .map(line => JSON.parse(line.slice(6)));
  const created = events.filter(e => e.type === 'thread.created');
  assert.equal(created.length, 1);
  const thread = created[0].thread.id;
  const items = await owner.beta.chatkit.threads.listItems(thread, {order: 'asc'});
  const visible = items.data.filter(item => item.type === 'chatkit.assistant_message');
  const messages = events.filter(e => e.type === 'thread.item.done' && e.item.type === 'assistant_message');
  assert.deepEqual(visible.map(item => item.id), messages.map(e => e.item.id));
  const answers = visible.map(item => item.content.map(part => part.text).join(''));
  assert.deepEqual(answers, messages.map(e => e.item.content.map(part => part.text).join('')));
  const errors = events.filter(e => e.type === 'error');
  if (errors.length) {
    assert.equal(errors.length, 1);
    assert.deepEqual(errors[0], events.at(-1));
  }
  record.turns[name] = {thread, grant: grant.id, answers, error: errors[0] ?? null,
    wire: createHash('sha256').update(data).digest('hex')};
}

const standard = client(plan.key);
try {
  const grant = await issue(standard, 'input-limit');
  await turn('input', standard, grant, ' tree'.repeat(4250));
  let rate, limited, secondEnded;
  if (plan.rate_key) {
    rate = client(plan.rate_key);
    limited = await issue(rate, 'request-window');
    await turn('rate_first', rate, limited, question);
    await turn('rate_second', rate, limited, question);
    secondEnded = performance.now();
  }
  const chat = await standard.chat.completions.create({model: plan.model, temperature: 0,
    enable_thinking: false, max_completion_tokens: 24, messages: [{role: 'user', content: question}]});
  record.chat = {id: chat.id, choice: chat.choices[0], usage: chat.usage};
  if (limited) {
    await delay(Math.max(0, 61000 - (performance.now() - secondEnded)));
    record.elapsed_after_second_ms = performance.now() - secondEnded;
    await turn('rate_after_window', rate, limited, question);
  }
} finally {
  for (const {owner, grant} of grants) {
    const cancelled = await owner.beta.chatkit.sessions.cancel(grant.id);
    const reply = await post(grant, 'threads.list', {});
    await reply.arrayBuffer();
    record.retired.push({grant: grant.id, state: cancelled.status, subsequent_http: reply.status});
  }
}
process.stdout.write(JSON.stringify(record));

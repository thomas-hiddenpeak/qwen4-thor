// Exercise an actual output cutoff and a read-only project tool through ChatKit.
import assert from 'node:assert/strict';
import {createHash} from 'node:crypto';
import {readFileSync, writeFileSync} from 'node:fs';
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
assert.equal(base.pathname, '/v1');
assert.ok(!base.username && !base.password && !base.search && !base.hash);
const digest = data => createHash('sha256').update(data).digest('hex');
const {OpenAI, version} = loadSdk(plan.sdk, '7.47.0');
let requests = 0;
async function transport(input, options) {
  const url = new URL(input.url ?? input);
  assert.equal(url.origin, base.origin);
  assert.ok(url.pathname.startsWith('/v1/') && ++requests <= 24);
  return fetch(input, options);
}
const client = apiKey => new OpenAI({apiKey, baseURL: base.href, maxRetries: 0,
  timeout: 45000, fetch: transport});
const limited = client(plan.limitedKey);
const owner = client(plan.key);
const cutoff = 'The response reached its output token limit.';
const name = 'read_release';
const selector = plan.receiptSha256;
assert.match(selector, /^[0-9a-f]{64}$/);
const records = {sdk: version, turns: {}, toolExecutions: 0};
const grants = [];

async function grant(customer, properties) {
  const agent = await customer.beta.agents.create({model: plan.model, reasoning: {effort: 'none'},
    instructions: 'Follow the user request. Use read_release when asked. After receiving the tool result, answer with the revision integer alone.',
    tools: [{type: 'function', name, description: 'Read the registered project release revision.',
      parameters: {type: 'object', properties, required: Object.keys(properties), additionalProperties: false}}]});
  const session = await customer.beta.chatkit.sessions.create({user: 'terminal-history-reader',
    workflow: {id: agent.id}, rate_limits: {max_requests_per_1_minute: 24},
    chatkit_configuration: {history: {enabled: true}}});
  grants.push([customer, session]);
  return session;
}

async function browser(session, label, type, params, expected = 200) {
  const response = await transport(base.href + '/chatkit', {method: 'POST',
    signal: AbortSignal.timeout(45000),
    headers: {Authorization: 'Bearer ' + session.client_secret, 'Content-Type': 'application/json'},
    body: JSON.stringify({type, params})});
  const data = Buffer.from(await response.arrayBuffer());
  assert.ok(data.length > 0 && data.length < 1048576);
  writeFileSync(join(plan.output, label + '.wire'), data, {flag: 'wx', mode: 0o600});
  assert.equal(response.status, expected, label);
  if (expected !== 200) return JSON.parse(data);
  assert.match(response.headers.get('content-type'), /text\/event-stream/);
  return data.toString().split(/\r?\n/).filter(line => line.startsWith('data: '))
    .map(line => JSON.parse(line.slice(6)));
}
const message = (text, force = false) => ({content: [{type: 'input_text', text}], attachments: [],
  inference_options: force ? {tool_choice: {id: name}} : {}});
const done = (events, kind) => events.filter(e => e.type === 'thread.item.done' && e.item.type === kind)
  .map(e => e.item);
const text = item => item.content.map(part => part.text).join('');
const threadId = events => {
  const opened = events.filter(e => e.type === 'thread.created');
  assert.equal(opened.length, 1);
  return opened[0].thread.id;
};
async function history(customer, thread) {
  const rows = await customer.beta.chatkit.threads.listItems(thread, {order: 'asc'});
  assert.equal(rows.has_more, false);
  return rows.data;
}
function checkCutoff(events) {
  const errors = events.filter(e => e.type === 'error');
  assert.deepEqual(errors, [events.at(-1)]);
  assert.equal(errors[0].code, 'custom');
  assert.equal(errors[0].message, cutoff);
  assert.equal(errors[0].allow_retry, false);
  assert.equal(done(events, 'client_tool_call').length, 0);
}
function complete(events) {
  assert.ok(events.length > 0 && !events.some(e => e.type === 'error'));
}
try {
  const restricted = await grant(limited, {manifest: {type: 'string', enum: [selector]}});
  const ordinary = await grant(owner, {});
  const long = await browser(restricted, 'limited-text', 'threads.create', {input: message(
    'Write the English names of every integer from one through ninety, in order, separated by spaces. Start immediately.')});
  checkCutoff(long);
  const longId = threadId(long);
  const items = await history(limited, longId);
  const partial = done(long, 'assistant_message').map(text);
  assert.equal(partial.length, 1);
  assert.ok(partial[0].trim().length > 0);
  assert.deepEqual(items.filter(i => i.type === 'chatkit.assistant_message').map(text), partial);
  records.turns.limitedText = {thread: longId, partial, terminal: long.at(-1)};

  const interrupted = await browser(restricted, 'limited-call', 'threads.create', {input: message(
    'Call read_release using the exact registered manifest identifier ' + selector + '.', true)});
  checkCutoff(interrupted);
  const interruptedId = threadId(interrupted);
  const afterCutoff = await history(limited, interruptedId);
  assert.ok(!afterCutoff.some(i => i.type === 'chatkit.client_tool_call'));
  const stale = await browser(restricted, 'stale-fill', 'threads.add_client_tool_output',
    {thread_id: interruptedId, result: {revision: 0}}, 409);
  assert.equal(stale.error.code, 'chatkit_no_pending_tool');
  const follow = await browser(restricted, 'follow', 'threads.add_user_message', {thread_id: interruptedId,
    input: message('What is 6 times 7? Reply only with the integer. Do not use a tool.')});
  complete(follow);
  const followText = done(follow, 'assistant_message').map(text);
  assert.deepEqual(followText.map(s => s.trim()), ['42']);
  const advanced = await history(limited, interruptedId);
  assert.ok(advanced.some(i => i.type === 'chatkit.assistant_message' && text(i).trim() === '42'));
  records.turns.limitedCall = {thread: interruptedId, terminal: interrupted.at(-1),
    rejectedOutput: stale.error.code, continuation: followText[0].trim()};

  const first = await browser(ordinary, 'confirmed-call', 'threads.create', {input: message(
    'Call read_release to look up the current registered project revision.', true)});
  complete(first);
  const confirmedId = threadId(first);
  const calls = done(first, 'client_tool_call');
  assert.equal(calls.length, 1);
  const [call] = calls;
  assert.equal(call.status, 'pending');
  assert.equal(call.name, name);
  assert.deepEqual(call.arguments, {});
  await assert.rejects(limited.beta.chatkit.threads.retrieve(confirmedId), error => error.status === 404);
  const receipt = readFileSync(plan.receipt);
  assert.equal(digest(receipt), selector);
  const revision = JSON.parse(receipt).state.policy.revision;
  assert.ok(Number.isSafeInteger(revision) && revision > 0);
  records.toolExecutions++;
  const result = {thread_id: confirmedId, result: {revision}};
  const filled = await browser(ordinary, 'confirmed-fill', 'threads.add_client_tool_output', result);
  complete(filled);
  const answer = done(filled, 'assistant_message').map(text);
  assert.deepEqual(answer.map(s => s.trim()), [String(revision)]);
  const persisted = await history(owner, confirmedId);
  const confirmed = persisted.filter(i => i.type === 'chatkit.client_tool_call');
  assert.equal(confirmed.length, 1);
  assert.equal(confirmed[0].id, call.id);
  assert.equal(confirmed[0].call_id, call.call_id);
  assert.equal(confirmed[0].status, 'completed');
  assert.deepEqual(JSON.parse(confirmed[0].output), result.result);
  const duplicate = await browser(ordinary, 'duplicate-fill', 'threads.add_client_tool_output', result, 409);
  assert.equal(duplicate.error.code, 'chatkit_no_pending_tool');
  records.turns.confirmed = {thread: confirmedId, call: call.call_id, item: call.id, revision,
    answer: answer[0].trim(), receiptSha256: selector, duplicate: duplicate.error.code, crossTenant: 404};
} finally {
  for (const [customer, session] of grants) {
    const revoked = await customer.beta.chatkit.sessions.cancel(session.id);
    assert.equal(revoked.id, session.id);
  }
}
records.requests = requests;
assert.equal(records.toolExecutions, 1);
process.stdout.write(JSON.stringify(records));

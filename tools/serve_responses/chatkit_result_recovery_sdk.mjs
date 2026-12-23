// Return a real read-only tool result after the managed core changes generation.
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
assert.equal(base.hostname, '127.0.0.1');
assert.equal(base.protocol, 'http:');
assert.equal(base.pathname, '/v1');
assert.ok(base.port && !base.search && !base.hash && !base.username && !base.password);
const {OpenAI, version} = loadSdk(plan.sdk, '7.47.0');
let requests = 0;
function transport(resource, options) {
  const url = new URL(resource.url ?? resource);
  assert.equal(url.origin, base.origin);
  assert.ok(url.pathname.startsWith('/v1/') && ++requests <= 10);
  return fetch(resource, options);
}
const client = apiKey => new OpenAI({apiKey, baseURL: base.href, timeout: 50000,
  maxRetries: 0, fetch: transport});
const owner = client(plan.key);
const peer = client(plan.peer);
const restoring = plan.mode === 'restore';
assert.ok(restoring || plan.mode === 'prepare');
assert.equal(Boolean(plan.previous), restoring);
const name = 'read_release';
const hash = data => createHash('sha256').update(data).digest('hex');
const flow = restoring ? plan.previous.workflow : (await owner.beta.agents.create({
  model: plan.model, reasoning: {effort: 'none'},
  instructions: 'Follow the user request. Use read_release when asked. After receiving the tool result, answer with the revision integer alone.',
  tools: [{type: 'function', name, description: 'Read the registered project release revision.',
    parameters: {type: 'object', properties: {}, required: [], additionalProperties: false}}]
})).id;
const session = await owner.beta.chatkit.sessions.create({user: 'terminal-history-reader',
  workflow: {id: flow}, chatkit_configuration: {history: {enabled: true}}});
async function browser(label, type, params, expected = 200) {
  const res = await transport(base.href + '/chatkit', {method: 'POST',
    signal: AbortSignal.timeout(45000),
    headers: {Authorization: 'Bearer ' + session.client_secret, 'Content-Type': 'application/json'},
    body: JSON.stringify({type, params})});
  const data = Buffer.from(await res.arrayBuffer());
  assert.ok(data.length > 0 && data.length <= 1048576);
  writeFileSync(join(plan.output, label + '.wire'), data, {mode: 0o600, flag: 'wx'});
  assert.equal(res.status, expected);
  if (!res.headers.get('content-type')?.includes('text/event-stream')) return JSON.parse(data);
  const events = data.toString().split(/\r?\n/).filter(line => line.startsWith('data: '))
    .map(line => JSON.parse(line.slice(6)));
  assert.ok(events.length && !events.some(event => event.type === 'error'));
  return events;
}
const done = (events, type) => events.filter(e => e.type === 'thread.item.done' &&
  e.item.type === type).map(e => e.item);
let result;
try {
  if (!restoring) {
    const events = await browser('tool-request', 'threads.create', {input: {attachments: [],
      content: [{type: 'input_text', text: 'Call read_release to look up the current registered project revision.'}],
      inference_options: {tool_choice: {id: name}}}});
    const opened = events.filter(e => e.type === 'thread.created');
    assert.equal(opened.length, 1);
    const thread = opened[0].thread.id;
    const calls = done(events, 'client_tool_call');
    assert.equal(calls.length, 1);
    assert.equal(calls[0].status, 'pending');
    assert.equal(calls[0].name, name);
    assert.deepEqual(calls[0].arguments, {});
    result = {workflow: flow, thread, item: calls[0].id, call: calls[0].call_id, toolExecutions: 0};
  } else {
    const original = plan.previous;
    const history = await browser('restored-history', 'items.list', {thread_id: original.thread, order: 'asc'});
    assert.equal(history.has_more, false);
    const calls = history.data.filter(item => item.type === 'client_tool_call');
    assert.equal(calls.length, 1);
    assert.equal(calls[0].id, original.item);
    assert.equal(calls[0].call_id, original.call);
    assert.equal(calls[0].status, 'pending');
    assert.equal(calls[0].name, name);
    assert.deepEqual(calls[0].arguments, {});
    const record = await owner.responses.retrieve(original.response);
    const native = record.output.filter(item => item.type === 'function_call');
    assert.equal(native.length, 1);
    assert.equal(native[0].id, original.item);
    assert.equal(native[0].call_id, original.call);
    assert.equal(native[0].status, 'completed');
    await assert.rejects(peer.responses.retrieve(original.response), error => error.status === 404);
    const bytes = readFileSync(plan.receipt);
    assert.equal(hash(bytes), plan.receiptSha256);
    const revision = JSON.parse(bytes).state.policy.revision;
    assert.ok(Number.isSafeInteger(revision) && revision > 0);
    assert.equal(revision, plan.revision);
    const params = {thread_id: original.thread, result: {revision}};
    const filled = await browser('tool-result', 'threads.add_client_tool_output', params);
    assert.equal(done(filled, 'client_tool_call').length, 0);
    const answers = done(filled, 'assistant_message').map(m => m.content.map(p => p.text).join('').trim());
    assert.deepEqual(answers, [String(revision)]);
    const duplicate = await browser('duplicate-result', 'threads.add_client_tool_output', params, 409);
    assert.equal(duplicate.error.code, 'chatkit_no_pending_tool');
    result = {...original, answer: answers[0], revision, duplicate: 409, foreignStatus: 404, toolExecutions: 1};
  }
} finally {
  const revoked = await owner.beta.chatkit.sessions.cancel(session.id);
  assert.equal(revoked.id, session.id);
}
assert.equal(requests, restoring ? 7 : 4);
process.stdout.write(JSON.stringify({...result, sdk: version, requests}));

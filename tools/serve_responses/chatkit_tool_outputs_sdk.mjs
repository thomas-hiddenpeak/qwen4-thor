// Exercise ChatKit's browser and management views of the same tool results.
import assert from 'node:assert/strict';
import {createHash} from 'node:crypto';
import {mkdirSync, readFileSync, writeFileSync} from 'node:fs';
import {join} from 'node:path';
import {loadSdk} from '../serve_protocol/sdk.mjs';

let input = '';
for await (const part of process.stdin) {
  input += part;
  assert.ok(Buffer.byteLength(input) <= 16384);
}
const plan = JSON.parse(input);
const base = new URL(plan.base);
assert.ok(['https:', 'http:'].includes(base.protocol));
assert.equal(base.hostname, '127.0.0.1');
assert.equal(base.pathname, '/v1');
assert.ok(base.port && !base.search && !base.hash && !base.username && !base.password);
mkdirSync(plan.out, {mode: 0o700});
const sha = bytes => createHash('sha256').update(bytes).digest('hex');
const calls = [], wire = [];
function saveWire(label, bytes, status, mime) {
  assert.ok(bytes.length > 0 && bytes.length <= (1 << 20));
  const file = String(wire.length + 1).padStart(2, '0') + '-' + label + '.wire';
  writeFileSync(join(plan.out, file), bytes, {mode: 0o600, flag: 'wx'});
  wire.push({file, sha256: sha(bytes), status, mime});
}
async function transport(resource, options) {
  const url = new URL(resource.url ?? resource);
  assert.equal(url.origin, base.origin);
  assert.ok(url.pathname.startsWith('/v1/') && calls.length < 21);
  const response = await fetch(resource, options);
  const trace = response.headers.get('x-request-id');
  assert.match(trace, /^req-[a-f0-9]{32}$/);
  calls.push({path: url.pathname, status: response.status, trace});
  if (url.pathname.startsWith('/v1/chatkit/threads/') && url.pathname.endsWith('/items')) {
    const bytes = Buffer.from(await response.clone().arrayBuffer());
    saveWire('management-items', bytes, response.status, 'application/json');
  }
  return response;
}
const {OpenAI, version} = loadSdk(plan.sdk);
const client = apiKey => new OpenAI({baseURL: base.href, apiKey, timeout: 55000,
  maxRetries: 0, fetch: transport});
const owner = client(plan.key), peer = client(plan.other);
const name = 'read_release';
const agent = await owner.beta.agents.create({model: plan.model, reasoning: {effort: 'none'},
  instructions: 'Execute read_release when requested. Base the final answer only on its result. ' +
    'A null result means MISSING. Represent a boolean as lowercase text. For an object, return the revision number as text.',
  tools: [{type: 'function', name, description: 'Read the requested value from the actual project publication record.',
    parameters: {type: 'object', properties: {}, required: [], additionalProperties: false}}],
  text: {format: {type: 'json_schema', schema: {type: 'object', properties: {answer: {type: 'string'}},
    required: ['answer'], additionalProperties: false}}}});
const session = await owner.beta.chatkit.sessions.create({user: 'project-release-reader',
  workflow: {id: agent.id}, rate_limits: {max_requests_per_1_minute: 30},
  chatkit_configuration: {automatic_thread_titling: {enabled: false}}});
async function browser(label, type, params, expected = 200) {
  const response = await transport(base.href + '/chatkit', {method: 'POST',
    headers: {Authorization: 'Bearer ' + session.client_secret, 'Content-Type': 'application/json'},
    body: JSON.stringify({type, params}), signal: AbortSignal.timeout(50000)});
  const bytes = Buffer.from(await response.arrayBuffer());
  const mime = response.headers.get('content-type').split(';')[0];
  saveWire(label, bytes, response.status, mime);
  assert.equal(response.status, expected, label);
  if (mime === 'application/json') return JSON.parse(bytes);
  assert.equal(mime, 'text/event-stream');
  const events = bytes.toString().split(/\r?\n/).filter(line => line.startsWith('data: '))
    .map(line => JSON.parse(line.slice(6)));
  assert.ok(events.length && !events.some(event => event.type === 'error'), label);
  return events;
}
function single(items, predicate) {
  const matches = items.filter(predicate);
  assert.equal(matches.length, 1);
  return matches[0];
}
const questions = {
  missing: 'Read the latest publication record and return its optional incident_ticket. If it is absent, answer MISSING.',
  started: 'Read the latest publication record. Did its registration start any models? Answer true or false.',
  record: 'Read the project publication record and return the publication revision as a decimal string.'
};
function lookup(kind) {
  const bytes = readFileSync(plan.release);
  assert.equal(sha(bytes), plan.release_sha256);
  const pub = JSON.parse(bytes).publication;
  assert.equal(pub.desired, 'STOPPED');
  assert.ok(Number.isSafeInteger(pub.publication_revision));
  assert.equal(pub.model_starts, 0);
  assert.ok(!Object.hasOwn(pub, 'incident_ticket'));
  const ticket = pub.incident_ticket ?? null;
  if (kind === 'missing') return {result: ticket, expected: 'MISSING'};
  if (kind === 'started') return {result: pub.model_starts > 0, expected: 'false'};
  return {result: {revision: pub.publication_revision, ticket}, expected: String(pub.publication_revision)};
}
const observations = {};
try {
  for (const [kind, question] of Object.entries(questions)) {
    const first = await browser(kind + '-create', 'threads.create', {input: {attachments: [],
      content: [{type: 'input_text', text: question}], inference_options: {tool_choice: {id: name}}}});
    const thread = single(first, e => e.type === 'thread.created').thread.id;
    const id = {thread_id: thread};
    const pending = single(first, e => e.type === 'thread.item.done' && e.item.type === 'client_tool_call').item;
    assert.equal(pending.name, name);
    assert.equal(pending.status, 'pending');
    assert.deepEqual(pending.arguments, {});
    assert.equal(Object.hasOwn(pending, 'output'), false);
    const stored = await browser(kind + '-pending', 'threads.get_by_id', id);
    assert.deepEqual(single(stored.items.data, i => i.type === 'client_tool_call'), pending);
    if (kind === 'missing') {
      const items = await owner.beta.chatkit.threads.listItems(thread, {order: 'asc'});
      const item = single(items.data, i => i.type === 'chatkit.client_tool_call');
      assert.equal(item.id, pending.id);
      assert.equal(item.status, 'in_progress');
      assert.equal(item.output, null);
    }

    const {result, expected} = lookup(kind);
    const fill = await browser(kind + '-fill', 'threads.add_client_tool_output', {...id, result});
    const completed = single(fill, e => e.type === 'thread.item.replaced').item;
    assert.equal(completed.id, pending.id);
    assert.equal(completed.call_id, pending.call_id);
    assert.equal(completed.status, 'completed');
    assert.equal(Object.hasOwn(completed, 'output'), result !== null);
    if (result !== null) assert.deepEqual(completed.output, result);
    const message = single(fill, e => e.type === 'thread.item.done' && e.item.type === 'assistant_message').item;
    const answer = JSON.parse(message.content.map(c => c.text).join(''));
    assert.deepEqual(answer, {answer: expected});
    const history = await browser(kind + '-history', 'items.list', {...id, order: 'asc'});
    assert.deepEqual(single(history.data, i => i.type === 'client_tool_call'), completed);
    const list = await owner.beta.chatkit.threads.listItems(thread, {order: 'asc'});
    const management = single(list.data, i => i.type === 'chatkit.client_tool_call');
    assert.equal(management.call_id, pending.call_id);
    assert.equal(management.status, 'completed');
    assert.deepEqual(JSON.parse(management.arguments), {});
    assert.deepEqual(JSON.parse(management.output), result);
    if (kind === 'missing') {
      const duplicate = await browser('duplicate', 'threads.add_client_tool_output', {...id, result}, 409);
      assert.equal(duplicate.error.code, 'chatkit_no_pending_tool');
      await assert.rejects(peer.beta.chatkit.threads.retrieve(thread), e => e.status === 404);
    }
    observations[kind] = {thread, item: pending.id, call: pending.call_id, result,
      browser_output_present: Object.hasOwn(completed, 'output'), answer: answer.answer};
  }
} finally {
  const revoked = await owner.beta.chatkit.sessions.cancel(session.id);
  assert.equal(revoked.id, session.id);
}
assert.equal(calls.length, 21);
assert.equal(new Set(calls.map(row => row.trace)).size, 21);
assert.equal(wire.length, 17);
process.stdout.write(JSON.stringify({sdk: version, release_sha256: plan.release_sha256,
  observations, executions: 3, calls, wire}));

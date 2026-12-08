// Exercise ChatKit's browser and management views of the same tool results.
import assert from 'node:assert/strict';
import {createHash} from 'node:crypto';
import {mkdirSync, readFileSync, writeFileSync} from 'node:fs';
import {join} from 'node:path';
import {completeReads, single, verifyPending} from './chatkit_tool_rounds.mjs';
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
const maxReadsPerField = 2;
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
  assert.ok(url.pathname.startsWith('/v1/') && calls.length < 21 + 3 * (maxReadsPerField - 1));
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
const fields = {missing: 'incident_ticket', started: 'models_started', record: 'publication'};
const agent = await owner.beta.agents.create({model: plan.model, reasoning: {effort: 'none'},
  instructions: 'Use read_release to look up the field requested by the user in the saved publication receipt. ' +
    'The receipt is immutable. One lookup fully resolves each field, including a missing ticket. ' +
    'Copy a returned JSON boolean unchanged into answer. A null result is final and means MISSING. ' +
    'For a publication object, copy its revision number as text. The receipt records an earlier operation.',
  tools: [{type: 'function', name, description: 'Read one field from the saved project publication receipt. ' +
    'models_started reports whether the publication operation started a model.',
    parameters: {type: 'object', properties: {field: {type: 'string', enum: Object.values(fields)}},
      required: ['field'], additionalProperties: false}}],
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
const questions = {
  missing: 'Look up incident_ticket in the saved publication receipt. Return MISSING if the tool returns null.',
  started: 'Look up models_started in the saved publication receipt. Copy the returned boolean into answer as lowercase text.',
  record: 'Look up publication in the saved receipt. Return the revision from that object as a decimal string.'
};
function lookup(field) {
  const bytes = readFileSync(plan.release);
  assert.equal(sha(bytes), plan.release_sha256);
  const pub = JSON.parse(bytes).publication;
  assert.equal(pub.desired, 'STOPPED');
  assert.ok(Number.isSafeInteger(pub.publication_revision));
  assert.equal(pub.model_starts, 0);
  assert.ok(!Object.hasOwn(pub, 'incident_ticket'));
  const ticket = pub.incident_ticket ?? null;
  if (field === 'incident_ticket') return {result: ticket, expected: 'MISSING'};
  if (field === 'models_started') {
    const started = pub.model_starts > 0;
    return {result: started, expected: String(started)};
  }
  assert.equal(field, 'publication');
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
    verifyPending(pending, name, fields[kind]);
    const stored = await browser(kind + '-pending', 'threads.get_by_id', id);
    assert.deepEqual(single(stored.items.data, i => i.type === 'client_tool_call'), pending);
    if (kind === 'missing') {
      const items = await owner.beta.chatkit.threads.listItems(thread, {order: 'asc'});
      const item = single(items.data, i => i.type === 'chatkit.client_tool_call');
      assert.equal(item.id, pending.id);
      assert.equal(item.status, 'in_progress');
      assert.equal(item.output, null);
    }

    const {completed, result, expected, answer, outstanding} = await completeReads(pending, {
      name, field: fields[kind], limit: maxReadsPerField, lookup,
      submit: (round, result) => browser(kind + '-fill' + (round ? '-' + (round + 1) : ''),
        'threads.add_client_tool_output', {...id, result})
    });
    const history = await browser(kind + '-history', 'items.list', {...id, order: 'asc'});
    const tools = history.data.filter(item => item.type === 'client_tool_call');
    assert.deepEqual(tools, outstanding ? [...completed, outstanding] : completed);
    const page = await owner.beta.chatkit.threads.listItems(thread, {order: 'asc'});
    const management = page.data.filter(item => item.type === 'chatkit.client_tool_call');
    assert.equal(management.length, tools.length);
    for (const item of completed) {
      const publicItem = single(management, row => row.id === item.id);
      assert.equal(publicItem.call_id, item.call_id);
      assert.equal(publicItem.status, 'completed');
      assert.deepEqual(JSON.parse(publicItem.arguments), pending.arguments);
      assert.deepEqual(JSON.parse(publicItem.output), result);
    }
    if (outstanding) {
      const publicItem = single(management, row => row.id === outstanding.id);
      assert.equal(publicItem.status, 'in_progress');
      assert.equal(publicItem.output, null);
    }
    if (kind === 'missing') {
      if (!outstanding) {
        const duplicate = await browser('duplicate', 'threads.add_client_tool_output', {...id, result}, 409);
        assert.equal(duplicate.error.code, 'chatkit_no_pending_tool');
      }
      await assert.rejects(peer.beta.chatkit.threads.retrieve(thread), e => e.status === 404);
    }
    observations[kind] = {thread, item: pending.id, call: pending.call_id, field: pending.arguments.field,
      result, expected, browser_output_present: Object.hasOwn(completed[0], 'output'), answer,
      rounds: completed.map(item => ({item: item.id, call: item.call_id})),
      pending_after_budget: outstanding?.call_id ?? null};
  }
} finally {
  const revoked = await owner.beta.chatkit.sessions.cancel(session.id);
  assert.equal(revoked.id, session.id);
}
const outcomes = Object.values(observations);
const executions = outcomes.reduce((sum, item) => sum + item.rounds.length, 0);
const extras = executions - outcomes.length;
const skippedDuplicate = observations.missing.pending_after_budget ? 1 : 0;
assert.equal(calls.length, 21 + extras - skippedDuplicate);
assert.equal(new Set(calls.map(row => row.trace)).size, calls.length);
assert.equal(wire.length, 17 + extras - skippedDuplicate);
const mismatches = Object.entries(observations)
  .filter(([, item]) => item.answer !== item.expected).map(([kind]) => kind);
process.stdout.write(JSON.stringify({sdk: version, release_sha256: plan.release_sha256,
  observations, executions, calls, wire, answer_mismatches: mismatches}));
if (mismatches.length) {
  process.stderr.write('Incorrect tool-grounded answer for ' + mismatches.join(', ') + '\n');
  process.exitCode = 2;
}

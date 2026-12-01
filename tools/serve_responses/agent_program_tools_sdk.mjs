// Exercise a registered client callback followed by one authenticated project read.
import assert from 'node:assert/strict';
import {createHash} from 'node:crypto';
import {readSync, writeSync} from 'node:fs';
import {setTimeout as delay} from 'node:timers/promises';
import {loadSdk} from '../serve_protocol/sdk.mjs';

let input = '';
for await (const data of process.stdin) {
  input += data;
  assert.ok(Buffer.byteLength(input) <= 16384);
}
const p = JSON.parse(input);
const base = new URL(p.base), target = new URL(p.url);
assert.equal(base.protocol, 'https:');
assert.equal(base.hostname, '127.0.0.1');
assert.equal(target.protocol, 'https:');
assert.equal(target.hostname, 'localhost');
const {OpenAI, version} = loadSdk(p.sdk);
assert.equal(version, '7.47.0');
const client = apiKey => new OpenAI({baseURL: base.href, apiKey, maxRetries: 0, timeout: 90000});
const owner = client(p.key), peer = client(p.other);
const agents = owner.beta.agents, sessions = agents.sessions;
const feature = 'programmatic_tool_calling';
const caps = await owner.get('/capabilities');
assert.ok(caps.agent_sessions.tool_types.includes(feature));
assert.deepEqual(caps.chatkit.workflow_programmatic_tools, {
  tool_choice_id: feature, children: ['function', 'mcp']});
const vault = await agents.vaults.create({name: 'project records'});
const credential = await agents.vaults.credentials.create(vault.id, {name: 'project reader',
  auth: {type: 'static_bearer', mcp_server_url: target.href, token: p.secret}});
const selection = {path: 'docs/MODEL.md', start_line: 1, line_count: 3};
const code = 'const a=await tools.select_project_record({}); ' +
  'const r=await tools["mcp:project"].read_project_record(a); text(r.structuredContent.source.citation);';
const prompt = 'Use the JavaScript program tool. Execute exactly this code in one call: ' + code;
const registered = await agents.create({model: p.model, reasoning: {effort: 'none'},
  instructions: 'For a project request, call q4t_builtin_program once with the supplied JavaScript. ' +
    'After the program returns, answer with its exact document citation.',
  tools: [{type: feature}, {type: 'function', name: 'select_project_record',
    description: 'Return the selected project record and line range.',
    parameters: {type: 'object', properties: {}, required: [], additionalProperties: false}},
    {type: 'mcp', server_label: 'project', connection_origin: 'service', required: true,
      allowed_tools: ['read_project_record'], credential_id: credential.id,
      request_metadata: {project: 'q4t'}, transport: {type: 'http', server_url: target.href,
        headers: {'x-q4t-project': p.header}}}]});
assert.equal(registered.tools.find(t => t.type === feature).enabled, true);
assert.ok(registered.tools.every(t => !Object.hasOwn(t, 'allowed_callers')));
const grant = await owner.beta.chatkit.sessions.create({user: 'release-reviewer', workflow: {id: registered.id}});
const digest = bytes => createHash('sha256').update(bytes).digest('hex');
const programCall = /^call_p_[0-9a-f]{56}$/;
function publicItems(items) {
  for (const item of items) {
    assert.ok(!['program', 'program_output'].includes(item.type));
    assert.ok(!Object.hasOwn(item, 'fingerprint') && !Object.hasOwn(item, 'caller'));
  }
  const wire = JSON.stringify(items);
  assert.ok([p.secret, p.header, grant.client_secret].every(value => !wire.includes(value)));
}
function observe(phase) {
  if (p.observer_fd === undefined) return;
  const bytes = Buffer.from(phase + '\n'), ack = Buffer.alloc(1);
  assert.equal(writeSync(p.observer_fd, bytes), bytes.length);
  assert.equal(readSync(p.observer_fd, ack, 0, 1, null), 1);
  assert.equal(ack[0], 1);
}
observe('before_agent');
const stream = await sessions.create({agent_id: registered.id, vault_ids: [vault.id],
  environment: {type: 'none'}, input: prompt, stream: true});
const streamHash = createHash('sha256');
let eventCount = 0, id, reachedAction = false;
for await (const event of stream) {
  if (event.type === 'agent.session.created') id = event.session.id;
  if (event.type === 'agent.session.requires_action') reachedAction = true;
  if (event.item) publicItems([event.item]);
  streamHash.update(JSON.stringify(event) + '\n');
  ++eventCount;
}
assert.ok(id && reachedAction);
const pending = await sessions.retrieve(id);
assert.equal(pending.status, 'requires_action');
assert.equal(pending.required_actions.length, 1);
const [action] = pending.required_actions;
assert.equal(action.name, 'select_project_record');
assert.deepEqual(action.arguments, {});
assert.match(action.call_id, programCall);
const result = {events: [{type: 'agent.session.input.tool_result', turn_id: action.turn_id,
  call_id: action.call_id, success: true, output: JSON.stringify(selection)}]};
await assert.rejects(peer.beta.agents.sessions.events.create(id, result), e => e.status === 404);
assert.equal((await sessions.events.create(id, result).asResponse()).status, 202);
const end = Date.now() + 60000;
let finished = await sessions.retrieve(id);
while (finished.status === 'in_progress' && Date.now() < end) {
  await delay(1000);
  finished = await sessions.retrieve(id);
}
assert.equal(finished.status, 'idle');
const terminal = await sessions.turns.retrieve(action.turn_id, {session_id: id});
assert.equal(terminal.id, action.turn_id);
assert.equal(terminal.status, 'completed');
const items = (await sessions.turns.items.list(action.turn_id, {session_id: id, order: 'asc'})).data;
publicItems(items);
const results = items.filter(i => i.type === 'function_call_output');
assert.equal(results.length, 1);
assert.equal(results[0].call_id, action.call_id);
assert.deepEqual(JSON.parse(results[0].output), selection);
const calls = items.filter(i => i.type === 'mcp_call');
assert.equal(calls.length, 1);
assert.equal(calls[0].status, 'completed');
assert.match(calls[0].id, /^mcp_p_[0-9a-f]{56}$/);
assert.deepEqual(calls[0].arguments, selection);
const source = calls[0].output.structuredContent.source;
assert.equal(source.citation, p.citation);
const agentAnswer = items.filter(i => i.role === 'assistant')
  .flatMap(i => i.content).map(part => part.text).join('');
assert.ok(agentAnswer.includes(p.citation), 'Agent reply omitted the document citation');
observe('after_agent');

const exchanges = [];
async function rpc(type, params, status) {
  const body = JSON.stringify({type, params});
  const reply = await fetch(base.href + '/chatkit', {method: 'POST', signal: AbortSignal.timeout(90000),
    headers: {Authorization: 'Bearer ' + grant.client_secret, 'Content-Type': 'application/json'}, body});
  const wire = await reply.text();
  assert.equal(reply.status, status, type);
  assert.ok([p.secret, p.header, grant.client_secret].every(value => !wire.includes(value)));
  exchanges.push({type, status, request_sha256: digest(body), response_sha256: digest(wire)});
  if (!reply.headers.get('content-type')?.includes('text/event-stream')) return JSON.parse(wire);
  const events = wire.split(/\r?\n/).filter(line => line.startsWith('data: ')).map(line => JSON.parse(line.slice(6)));
  assert.ok(events.length && events.every(e => e.type !== 'error'));
  publicItems(events.filter(e => e.item).map(e => e.item));
  return events;
}
const request = {input: {content: [{type: 'input_text', text: prompt}], attachments: [],
  inference_options: {tool_choice: {id: feature}}}};
const created = await rpc('threads.create', request, 200);
const thread = created.find(e => e.type === 'thread.created').thread.id;
const callbacks = created.filter(e => e.type === 'thread.item.done' && e.item.type === 'client_tool_call');
assert.equal(callbacks.length, 1);
const call = callbacks[0].item;
assert.equal(call.name, 'select_project_record');
assert.deepEqual(call.arguments, {});
assert.match(call.call_id, programCall);
const returned = await rpc('threads.add_client_tool_output', {thread_id: thread, result: selection}, 200);
const actual = returned.find(e => e.type === 'thread.item.replaced').item;
assert.equal(actual.call_id, call.call_id);
assert.deepEqual(actual.output, selection);
const answer = returned.filter(e => e.type === 'thread.item.done' && e.item.type === 'assistant_message').at(-1)?.item;
const browserAnswer = answer?.content.map(part => part.text).join('');
assert.ok(browserAnswer?.includes(p.citation), 'ChatKit reply omitted the document citation');
observe('after_browser');
const history = await rpc('items.list', {thread_id: thread, order: 'asc'}, 200);
publicItems(history.data);
assert.deepEqual(history.data.find(i => i.id === answer.id).content, answer.content);
await assert.rejects(peer.beta.chatkit.threads.retrieve(thread), e => e.status === 404);
await agents.vaults.credentials.delete(credential.id, {vault_id: vault.id});
observe('before_revoked');
const revoked = await rpc('threads.create', request, 404);
assert.equal(revoked.error.code, 'object_not_found');
observe('after_revoked');
process.stdout.write(JSON.stringify({version, agent_id: registered.id, thread, agent_session: id,
  issued_session: grant.id, agent_turn: terminal.status, agent_turn_id: terminal.id, agent_events: eventCount,
  event_stream_sha256: streamHash.digest('hex'), agent_callback: action.call_id,
  browser_callback: call.call_id, agent_mcp: calls[0].id, agent_calls: 1, browser_tool_callbacks: 1,
  agent_arguments: calls[0].arguments, document_sha256: source.sha256, citation: source.citation,
  agent_answer: agentAnswer, browser_answer: browserAnswer, browser_item: answer.id,
  browser_exchanges: exchanges, history_matches: true, peer_status: 404, revoked_status: 404}));

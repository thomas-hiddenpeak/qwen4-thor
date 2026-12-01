// One registered project tool through the Agent SDK and the ChatKit browser.
import assert from 'node:assert/strict';
import {loadSdk} from '../serve_protocol/sdk.mjs';

let input = '';
for await (const part of process.stdin) {
  input += part;
  assert.ok(Buffer.byteLength(input) <= 16384);
}
const p = JSON.parse(input);
const {OpenAI, version} = loadSdk(p.sdk);
const base = new URL(p.base), target = new URL(p.url);
assert.equal(base.protocol, 'https:');
assert.equal(base.hostname, '127.0.0.1');
assert.equal(target.protocol, 'https:');
assert.equal(target.hostname, 'localhost');
const client = key => new OpenAI({baseURL: base.href, apiKey: key,
  maxRetries: 0, timeout: 90000});
const owner = client(p.key), other = client(p.other);
const agents = owner.beta.agents, browser = owner.beta.chatkit;
const caps = await owner.get('/capabilities');
assert.deepEqual(caps.chatkit.workflow_mcp, {connection_origin: 'service',
  transport: 'http', tool_choice_id: 'server_label', vault_auth: 'explicit_credential_id'});
const vault = await agents.vaults.create({name: 'project records'});
const credential = await agents.vaults.credentials.create(vault.id, {name: 'read records',
  auth: {type: 'static_bearer', mcp_server_url: target.href, token: p.secret}});
const prompt = 'Call read_project_record with {"path":"docs/MODEL.md","start_line":1,"line_count":3}. ' +
  'Return the exact source citation from the result.';
const agent = await agents.create({model: p.model, reasoning: {effort: 'none'},
  instructions: 'Call read_project_record exactly once for the requested record. After it returns, reply only with its source citation.',
  tools: [{type: 'mcp', server_label: 'project', connection_origin: 'service', required: true,
    allowed_tools: ['read_project_record'], credential_id: credential.id,
    request_metadata: {project: 'q4t'}, transport: {type: 'http', server_url: target.href,
      headers: {'x-q4t-project': p.header}}}]});
const grant = await browser.sessions.create({user: 'release-reviewer', workflow: {id: agent.id}});
function privateFieldsAbsent(wire) {
  for (const value of [p.secret, p.header, grant.client_secret])
    assert.ok(!wire.includes(value), 'private transport or session value in public output');
}
const run = (await agents.sessions.create({agent_id: agent.id, vault_ids: [vault.id],
  environment: {type: 'none'}, input: prompt, stream: true})).withResultCollection();
for await (const event of run) privateFieldsAbsent(JSON.stringify(event));
const agentResult = await run.finalResult();
assert.equal(agentResult.turn.status, 'completed');
const items = (await agents.sessions.items.list(agentResult.session_id, {order: 'asc'})).data;
const calls = items.filter(i => i.type === 'mcp_call');
assert.equal(calls.length, 1);
assert.equal(calls[0].status, 'completed');
assert.equal(calls[0].output.structuredContent.source.citation, p.citation);
assert.ok(agentResult.output_text.includes(p.citation), 'Agent answer must cite the actual source');

async function rpc(type, params, expected) {
  const response = await fetch(base.href + '/chatkit', {method: 'POST',
    headers: {Authorization: 'Bearer ' + grant.client_secret, 'Content-Type': 'application/json'},
    signal: AbortSignal.timeout(90000), body: JSON.stringify({type, params})});
  assert.equal(response.status, expected, type);
  const wire = await response.text();
  privateFieldsAbsent(wire);
  if (expected !== 200 || !response.headers.get('content-type')?.includes('text/event-stream'))
    return JSON.parse(wire);
  const events = wire.split(/\r?\n/).filter(line => line.startsWith('data: '))
    .map(line => JSON.parse(line.slice(6)));
  assert.ok(events.length && !events.some(e => e.type === 'error'));
  return events;
}
const request = {input: {attachments: [], inference_options: {tool_choice: {id: 'project'}},
  content: [{type: 'input_text', text: prompt}]}};
const events = await rpc('threads.create', request, 200);
const thread = events.find(e => e.type === 'thread.created')?.thread.id;
const done = events.filter(e => e.type === 'thread.item.done').map(e => e.item);
assert.ok(thread && !done.some(i => i.type === 'client_tool_call'));
const answer = done.filter(i => i.type === 'assistant_message').at(-1);
assert.ok(answer?.content.map(p => p.text).join('').includes(p.citation),
  'ChatKit answer must cite the actual source');
const page = await rpc('items.list', {thread_id: thread, order: 'asc'}, 200);
assert.deepEqual(page.data.find(i => i.id === answer.id)?.content, answer.content);
await assert.rejects(other.beta.chatkit.threads.retrieve(thread), e => e.status === 404);
await agents.vaults.credentials.delete(credential.id, {vault_id: vault.id});
const revoked = await rpc('threads.create', request, 404);
assert.equal(revoked.error.code, 'object_not_found');
process.stdout.write(JSON.stringify({version, agent_id: agent.id, thread, agent_calls: 1,
  browser_tool_callbacks: 0, citation: p.citation, issued_session: grant.id, agent_turn: agentResult.turn.status,
  browser_item: answer.id, history_matches: true, peer_status: 404, revoked_status: 404}));

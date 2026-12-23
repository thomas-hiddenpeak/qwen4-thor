// Read the actual Agent and browser tool results through a managed service.
// Only the calling process retains the short-lived grant between generations.
import assert from 'node:assert/strict';
import {createHash} from 'node:crypto';
import {loadSdk} from '../serve_protocol/sdk.mjs';

let input = '';
for await (const part of process.stdin) {
  input += part;
  assert.ok(Buffer.byteLength(input) <= 32768);
}
const plan = JSON.parse(input);
const base = new URL(plan.base);
assert.equal(base.protocol, 'http:');
assert.equal(base.hostname, '127.0.0.1');
assert.ok(['prepare', 'restore'].includes(plan.phase));
const {OpenAI, version} = loadSdk(plan.sdk);
const hash = value => createHash('sha256').update(value).digest('hex');
const exchanges = [];
async function observed(url, init) {
  const request = new Request(url, init);
  assert.equal(new URL(request.url).origin, base.origin);
  const response = await fetch(request);
  const bytes = await response.clone().arrayBuffer();
  assert.ok(bytes.byteLength <= 2 * 1024 * 1024);
  exchanges.push({method: request.method, path: new URL(request.url).pathname,
    status: response.status, response_sha256: hash(Buffer.from(bytes))});
  return response;
}
const client = apiKey => new OpenAI({baseURL: base.href, apiKey, maxRetries: 0,
  timeout: 45000, fetch: observed});
const owner = client(plan.owner);
const other = client(plan.other);
const expected = plan.expected;
const caps = await owner.get('/capabilities');
assert.deepEqual(caps.chatkit.workflow_mcp, {connection_origin: 'service',
  transport: 'http', tool_choice_id: 'server_label', vault_auth: 'explicit_credential_id'});
const grant = plan.phase === 'prepare' ? await owner.beta.chatkit.sessions.create({
  user: 'release-reviewer', workflow: {id: expected.agent_id},
  chatkit_configuration: {history: {enabled: true}}
}) : plan.retained;
assert.ok(grant.id.startsWith('cksess_') && grant.client_secret.startsWith('cksec_'));
assert.ok(grant.expires_at > Date.now() / 1000);

async function rpc(type, params, status) {
  const response = await observed(base.href + '/chatkit', {method: 'POST',
    headers: {Authorization: 'Bearer ' + grant.client_secret, 'Content-Type': 'application/json'},
    signal: AbortSignal.timeout(45000), body: JSON.stringify({type, params})});
  assert.equal(response.status, status, type);
  const text = await response.text();
  assert.ok(!text.includes(grant.client_secret));
  return JSON.parse(text);
}
const browser = await rpc('items.list', {thread_id: expected.thread, order: 'asc'}, 200);
const answer = browser.data.find(item => item.id === expected.browser_item);
assert.equal(answer.type, 'assistant_message');
assert.equal(answer.content.map(part => part.text).join(''), expected.browser_answer);
const agentItems = (await owner.beta.agents.sessions.items.list(expected.agent_session,
  {order: 'asc'})).data;
const calls = agentItems.filter(item => item.type === 'mcp_call');
assert.equal(calls.length, 1);
const [call] = calls;
assert.equal(call.name, 'read_project_record');
assert.equal(call.status, 'completed');
assert.equal(call.error, null);
assert.deepEqual(call.arguments, expected.agent_arguments);
assert.equal(call.output.structuredContent.source.sha256, expected.document_sha256);
assert.equal(call.output.structuredContent.source.citation, expected.citation);
await assert.rejects(other.beta.chatkit.threads.retrieve(expected.thread),
  error => error.status === 404);
const rejected = await rpc('threads.create', {input: {attachments: [],
  inference_options: {tool_choice: {id: 'project'}},
  content: [{type: 'input_text', text: 'Read the same project record.'}]}}, 404);
assert.equal(rejected.error.code, 'object_not_found');
assert.equal(exchanges.length, plan.phase === 'prepare' ? 6 : 5);
const result = {sdk: version, id: expected.thread, grant: grant.id,
  browser_item: answer.id, answer: expected.browser_answer,
  browser_items_sha256: hash(JSON.stringify(browser.data)),
  agent_items_sha256: hash(JSON.stringify(agentItems)), tool_item: call.id,
  tool_name: call.name, document_sha256: expected.document_sha256,
  citation: expected.citation, revoked: rejected.error.code, peer: 404, exchanges};
const retained = {id: grant.id, client_secret: grant.client_secret, expires_at: grant.expires_at};
process.stdout.write(JSON.stringify({result, retained}));

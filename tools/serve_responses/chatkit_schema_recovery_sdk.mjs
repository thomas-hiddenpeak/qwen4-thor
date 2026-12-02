// Exercise the same signed ChatKit session after the managed service changes process.
import assert from 'node:assert/strict';
import {createHash} from 'node:crypto';
import {readFileSync} from 'node:fs';
import {loadSdk} from '../serve_protocol/sdk.mjs';

let input = '';
for await (const part of process.stdin) {
  input += part;
  assert.ok(Buffer.byteLength(input) < 32768);
}
const plan = JSON.parse(input);
const base = new URL(plan.base);
assert.equal(base.protocol, 'http:');
assert.equal(base.hostname, '127.0.0.1');
assert.ok(['primary', 'fallback'].includes(plan.role));
const {OpenAI, version} = loadSdk(plan.sdk);
assert.equal(version, '7.47.0');
const digest = value => createHash('sha256').update(value).digest('hex');
const source = readFileSync(new URL(
  '../../docs/evidence/serve-chatkit-registered-mcp-20261202/delivery.json', import.meta.url));
assert.equal(digest(source), plan.record_sha256);
const {publication_revision: revision, desired} = JSON.parse(source).publication;
const fields = {revision, desired};
const inputMode = plan.input_mode ?? 'text';
assert.ok(['text', 'quoted_record'].includes(inputMode));
const field = plan.role === 'primary' ? 'desired' : 'revision';
const replacement = field === 'desired' ? 'revision' : 'desired';
let instructions = 'You are a project release record reader. Extract the requested field from the supplied ' +
  'published service record and return it in the registered JSON format. Keep its original JSON type and value.';
if (inputMode === 'quoted_record') {
  instructions = field === 'revision'
    ? 'You read deployment records. Return the integer revision from the quoted record. ' +
      'An empty follow-up asks for the same revision from the conversation.'
    : 'You read deployment records. Return the string value of the desired field from the quoted record. ' +
      'An empty follow-up asks for the same field from the conversation.';
}
const text = name => ({verbosity: 'low', format: {type: 'json_schema', schema: {
  type: 'object', properties: {[name]: {type: name === 'revision' ? 'integer' : 'string'}},
  required: [name], additionalProperties: false}}});
const open = apiKey => new OpenAI({apiKey, baseURL: base.href, timeout: 90000, maxRetries: 0});
const owner = open(plan.owner);
const peer = open(plan.other);

async function prepare() {
  const app = await owner.beta.agents.create({
    model: plan.model, instructions, reasoning: {effort: 'none'}, text: text(field)});
  assert.deepEqual(app.text, text(field));
  assert.equal(app.instructions, instructions);
  const grant = await owner.beta.chatkit.sessions.create({workflow: {id: app.id}, user: 'release-reviewer',
    expires_after: {anchor: 'created_at', seconds: 600}});
  assert.ok(grant.client_secret.startsWith('cksec_'));
  const updated = await owner.beta.agents.update(app.id, {text: text(replacement)});
  assert.deepEqual(updated.text, text(replacement));
  const retained = {grant: grant.id, workflow: app.id, secret: grant.client_secret};
  return {retained, result: {id: grant.id, workflow: app.id, format: text(field), updated: updated.text,
    secret_sha256: digest(grant.client_secret), instructions_sha256: digest(instructions), sdk: version}};
}

async function restore() {
  const {grant, workflow, secret} = plan.retained;
  const current = await owner.beta.agents.retrieve(workflow);
  assert.deepEqual(current.text, text(replacement));
  assert.equal(current.instructions, instructions);
  const rpc = (type, params) => fetch(base.href + '/chatkit', {method: 'POST',
    headers: {Authorization: 'Bearer ' + secret, 'Content-Type': 'application/json'},
    signal: AbortSignal.timeout(90000), body: JSON.stringify({type, params})});
  const prompt = 'Read this published service record, and return only the single field required by the registered schema. ' +
    JSON.stringify(fields);
  const quoted = inputMode === 'quoted_record';
  const quote = JSON.stringify(fields);
  const input = quoted ? {content: [], quoted_text: quote} : {content: [{type: 'input_text', text: prompt}]};
  const response = await rpc('threads.create', {input: {...input, attachments: [], inference_options: {}}});
  assert.equal(response.status, 200);
  assert.match(response.headers.get('content-type'), /text\/event-stream/);
  const wire = await response.text();
  const events = wire.split(/\r?\n/).filter(line => line.startsWith('data: ')).map(line => JSON.parse(line.slice(6)));
  assert.ok(!events.some(event => event.type === 'error'));
  const thread = events.find(event => event.type === 'thread.created')?.thread.id;
  assert.ok(thread);
  const messages = events.filter(event => event.type === 'thread.item.done' && event.item.type === 'assistant_message');
  assert.equal(messages.length, 1);
  const message = messages[0].item;
  const answer = message.content.map(part => part.text).join('');
  // ChatKit renders typed refusals as text. The trusted driver correlates the original
  // Responses event before scoring the lookup; finish the tenant and revocation checks here.
  const items = (await owner.beta.chatkit.threads.listItems(thread, {order: 'asc'})).data;
  let quotedInput = {};
  if (quoted) {
    const users = events.filter(event => event.type === 'thread.item.done' && event.item.type === 'user_message');
    assert.equal(users.length, 1);
    const user = users[0].item;
    assert.deepEqual(user.content, []);
    assert.equal(user.quoted_text, quote);
    const storedUser = items.find(item => item.id === user.id);
    assert.equal(storedUser?.type, 'chatkit.user_message');
    assert.deepEqual(storedUser.content, [{type: 'quoted_text', text: quote}]);
    quotedInput = {quoted_user: user.id, quote_sha256: digest(quote)};
  }
  const stored = items.find(item => item.id === message.id);
  assert.equal(stored?.type, 'chatkit.assistant_message');
  assert.equal(stored.content.map(part => part.text).join(''), answer);
  await assert.rejects(peer.beta.chatkit.threads.retrieve(thread), error => error.status === 404);
  await assert.rejects(peer.beta.chatkit.sessions.cancel(grant), error => error.status === 404);
  const cancelled = await owner.beta.chatkit.sessions.cancel(grant);
  assert.equal(cancelled.status, 'cancelled');
  const denied = await rpc('threads.get_by_id', {thread_id: thread});
  assert.equal(denied.status, 401);
  await denied.arrayBuffer();
  return {result: {id: grant, workflow, secret_sha256: digest(secret), instructions_sha256: digest(current.instructions), sdk: version, format: text(field),
    updated: current.text, thread, message: message.id, answer, content_sha256: digest(answer), ...quotedInput,
    events: events.length, wire: digest(wire), peer_read: 404, peer_cancel: 404, revoked: 401}};
}

assert.ok(['prepare', 'restore'].includes(plan.phase));
process.stdout.write(JSON.stringify(plan.phase === 'prepare' ? await prepare() : await restore()));

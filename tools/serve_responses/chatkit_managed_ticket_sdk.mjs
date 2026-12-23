// Each invocation is a new browser client. The driver retains the credentials
// in private memory across the two model and TLS gateway generations.
import assert from 'node:assert/strict';
import {loadSdk} from '../serve_protocol/sdk.mjs';

let input = '';
for await (const chunk of process.stdin) input += chunk;
const plan = JSON.parse(input);
const {OpenAI, version} = loadSdk(plan.sdk);
const issue = plan.phase === 'issue';
assert.ok(issue || plan.phase === 'recover');
const limit = issue ? 10 : 5;
const traces = [];
let sent = 0;
async function observed(url, options) {
  const target = typeof url === 'string' || url instanceof URL ? String(url) : url.url;
  assert.ok(target.startsWith(plan.base + '/'));
  assert.ok(++sent <= limit);
  const res = await fetch(url, options);
  const trace = res.headers.get('x-request-id');
  assert.ok(trace);
  traces.push({status: res.status, trace});
  return res;
}
const client = apiKey => new OpenAI({apiKey, baseURL: plan.base,
  fetch: observed, maxRetries: 0, timeout: 45000});
const alpha = client(plan.key), beta = client(plan.other);
async function browser(secret, type, params, status = 200) {
  const res = await observed(plan.base + '/chatkit', {method: 'POST',
    signal: AbortSignal.timeout(45000), headers: {Authorization: 'Bearer ' + secret,
      'Content-Type': 'application/json'}, body: JSON.stringify({type, params})});
  assert.equal(res.status, status, type);
  if (res.headers.get('content-type').startsWith('application/json')) return res.json();
  const events = (await res.text()).split(/\r?\n/).filter(line => line.startsWith('data: '))
    .map(line => JSON.parse(line.slice(6)));
  assert.ok(!events.some(event => event.type === 'error'));
  return events;
}
const session = (owner, id) => owner.beta.chatkit.sessions.create({
  workflow: {id, state_variables: {revision: plan.revision}}, user: 'project-reader'});
async function prepare() {
  const lookup = "text({widget:{type:'Card',children:[{type:'Text',value:'issued '+actionContext.state_variables.revision}]}});";
  const file = new File([JSON.stringify({actions: {lookup}})], 'action.json', {type:'application/json'});
  const handler = await alpha.files.create({purpose:'user_data', file});
  const agent = await alpha.beta.agents.create({model: plan.model, reasoning: {effort:'none'},
    metadata: {q4t_chatkit_actions_file: handler.id}});
  const small = await session(alpha, agent.id);
  const events = await browser(small.client_secret, 'threads.create', {input: {attachments: [], inference_options: {},
    content: [{type:'input_text', text:'Reply only with the integer 2 plus 3.'}]}});
  const thread = events.find(event => event.type === 'thread.created').thread.id;
  const answer = events.find(event => event.type === 'thread.item.done' &&
    event.item.type === 'assistant_message').item.content.map(part => part.text).join('').trim();
  assert.equal(answer, '5');
  const instructions = '\u{1f4d8}'.repeat(1048576);
  const deployed = await alpha.beta.agents.update(agent.id, {instructions});
  assert.equal(deployed.instructions, instructions);
  const pinned = await session(alpha, agent.id);
  await alpha.files.delete(handler.id);
  const peerAgent = await beta.beta.agents.create({model: plan.model});
  const peer = await session(beta, peerAgent.id);
  for (const grant of [pinned, peer]) assert.ok(grant.client_secret.startsWith('cksec_q4t2.'));
  await browser(peer.client_secret, 'threads.list', {});
  return {answer, bytes: Buffer.byteLength(instructions), retained: {thread,
    id: pinned.id, secret: pinned.client_secret, peer: peer.client_secret}};
}
async function recover() {
  const {id, thread, secret, peer} = plan.retained;
  const action = {thread_id: thread, item_id: null, action: {type:'lookup', payload:{}}};
  const old = await browser(secret, 'threads.sync_custom_action', action);
  const value = old.updated_item.widget.children[0].value;
  assert.equal(value, 'issued ' + plan.revision);
  await browser(peer, 'threads.list', {}, 401);
  const cancelled = await alpha.beta.chatkit.sessions.cancel(id);
  assert.equal(cancelled.status, 'cancelled');
  await browser(secret, 'threads.sync_custom_action', action, 401);
  const reply = await beta.chat.completions.create({model: plan.model,
    messages:[{role:'user', content:'What is 6 times 7? Reply with the integer only.'}],
    temperature:0, max_tokens:64, reasoning_effort:'none'});
  const answer = reply.choices[0].message.content.trim();
  assert.equal(answer, '42');
  return {action: value, answer};
}
const result = await (issue ? prepare() : recover());
assert.equal(new Set(traces.map(row => row.trace)).size, limit);
console.log(JSON.stringify({version, traces, ...result}));

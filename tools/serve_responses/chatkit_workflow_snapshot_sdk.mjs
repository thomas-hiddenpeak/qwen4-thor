// Exercise the documented Agent input limit through native TLS, then execute
// the pinned ChatKit action after a redeployment and deletion of its source.
import assert from 'node:assert/strict';
import {loadSdk} from '../serve_protocol/sdk.mjs';

let input = '';
for await (const chunk of process.stdin) input += chunk;
const plan = JSON.parse(input);
const {OpenAI, version} = loadSdk(plan.sdk);
const requests = [];
async function observe(url, options) {
  const response = await fetch(url, options);
  const trace = response.headers.get('x-request-id');
  assert.ok(trace, 'missing request id');
  requests.push({trace, status: response.status});
  return response;
}
const client = apiKey => new OpenAI({
  apiKey, baseURL: plan.base, fetch: observe, maxRetries: 0, timeout: 45000,
});
const owner = client(plan.key);
const peer = client(plan.other);
async function browser(grant, type, params, status = 200) {
  const response = await observe(plan.base + '/chatkit', {
    method: 'POST', signal: AbortSignal.timeout(45000),
    headers: {Authorization: 'Bearer ' + grant.client_secret,
              'Content-Type': 'application/json'},
    body: JSON.stringify({type, params}),
  });
  assert.equal(response.status, status, type);
  if (response.headers.get('content-type').startsWith('application/json')) {
    return response.json();
  }
  const lines = (await response.text()).split(/\r?\n/);
  return lines.filter(line => line.startsWith('data: '))
    .map(line => JSON.parse(line.slice(6)));
}
function uploadHandler(prefix) {
  const lookup = `const value = ${JSON.stringify(prefix)} + actionContext.state_variables.revision;
    text({widget:{type:'Card',children:[{type:'Text',value}]}});`;
  const file = new File([JSON.stringify({actions: {lookup}})], 'action.json',
                        {type: 'application/json'});
  return owner.files.create({purpose: 'user_data', file});
}
const original = await uploadHandler('issued ');
const workflow = await owner.beta.agents.create({
  model: plan.model, reasoning: {effort: 'none'},
  metadata: {q4t_chatkit_actions_file: original.id},
});
const session = () => owner.beta.chatkit.sessions.create({
  workflow: {id: workflow.id, state_variables: {revision: plan.revision}},
  user: 'project-reader',
});
const first = await session();
const events = await browser(first, 'threads.create', {input: {
  attachments: [], inference_options: {},
  content: [{type: 'input_text', text: 'Reply only with the integer 2 plus 3.'}],
}});
assert.ok(!events.some(event => event.type === 'error'));
const thread = events.find(event => event.type === 'thread.created').thread.id;
const answer = events.find(event => event.type === 'thread.item.done' &&
  event.item.type === 'assistant_message').item.content.map(part => part.text).join('');
assert.equal(answer.trim(), '5');

const instructions = '\u{1f4d8}'.repeat(1048576);
const bytes = Buffer.byteLength(instructions);
assert.equal(bytes, 4194304);
const large = await owner.beta.agents.update(workflow.id, {instructions});
assert.ok(large.instructions === instructions);
const registeredBytes = Buffer.byteLength(JSON.stringify(large));
assert.ok(registeredBytes > bytes);
const pinned = await session();
assert.ok(pinned.client_secret && !JSON.stringify(pinned).includes('\u{1f4d8}'));
const replacement = await uploadHandler('updated ');
await owner.beta.agents.update(workflow.id, {
  instructions: 'Read the release record.',
  metadata: {q4t_chatkit_actions_file: replacement.id},
});
const current = await session();
await owner.files.delete(original.id);
const lookup = (grant, status) => browser(grant, 'threads.sync_custom_action', {
  thread_id: thread, item_id: null, action: {type: 'lookup', payload: {}},
}, status);
const value = result => result.updated_item.widget.children[0].value;
assert.equal(value(await lookup(pinned)), 'issued ' + plan.revision);
assert.equal(value(await lookup(current)), 'updated ' + plan.revision);
await assert.rejects(peer.beta.agents.retrieve(workflow.id), error => error.status === 404);
const cancelled = await owner.beta.chatkit.sessions.cancel(pinned.id);
assert.equal(cancelled.status, 'cancelled');
await lookup(pinned, 401);
const independent = await peer.chat.completions.create({
  model: plan.model, messages: [{role: 'user', content: 'What is 6 times 7? Reply with the integer only.'}],
  temperature: 0, max_tokens: 64, reasoning_effort: 'none',
});
assert.equal(independent.choices[0].message.content.trim(), '42');
assert.equal(new Set(requests.map(request => request.trace)).size, requests.length);
console.log(JSON.stringify({version, requests, instruction_bytes: bytes,
  registered_bytes: registeredBytes, revision: plan.revision,
  browser_answer: answer.trim(), independent_answer: '42'}));

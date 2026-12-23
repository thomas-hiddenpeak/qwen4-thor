import assert from 'node:assert/strict';
import {createHash} from 'node:crypto';
import {readFileSync} from 'node:fs';
import {loadSdk} from '../../tools/serve_protocol/sdk.mjs';

let raw = '';
for await (const part of process.stdin) {
  raw += part;
  assert.ok(Buffer.byteLength(raw) <= 65536);
}
const p = JSON.parse(raw);
const root = new URL(p.base);
assert.equal(root.hostname, '127.0.0.1');
assert.equal(root.protocol, 'https:');
const {OpenAI, version} = loadSdk(p.sdk, '7.47.0');
const calls = [];
const transport = async (request, init) => {
  const url = new URL(request.url ?? request);
  assert.equal(url.origin, root.origin);
  assert.ok(url.pathname.startsWith('/v1/') && calls.length < 12);
  const response = await fetch(request, init);
  calls.push({method:init?.method ?? 'GET', path:url.pathname, status:response.status});
  return response;
};
const client = key => new OpenAI({
  apiKey:key, baseURL:p.base, maxRetries:0, timeout:45000, fetch:transport,
});
const owner = client(p.key), peer = client(p.limitedKey);
const bytes = readFileSync(p.receipt);
assert.equal(createHash('sha256').update(bytes).digest('hex'), p.receiptSha256);
const revision = JSON.parse(bytes).state.policy.revision;
assert.equal(revision, p.revision);
const [python, web] = p.items;
assert.ok(python.type === 'code_interpreter_call' && python.code === null &&
  python.outputs === null && python.status === 'in_progress');
assert.ok(web.type === 'web_search_call' && web.status === 'completed' &&
  web.action.sources.length > 0);
const failed = {type:'web_search_call', id:'ws_observed_no_action', status:'failed'};
const interpreting = {type:'code_interpreter_call', id:'ci_observed_unknown',
  status:'interpreting', container_id:'cntr_reported', code:null, outputs:null};
const fn = {type:'function_call', name:'read_release', call_id:'history_python_0',
  arguments:'{}'};
const backfill = {type:'function_call_output', call_id:fn.call_id,
  output:JSON.stringify({revision})};
const history = [python, web, failed, interpreting, fn, backfill];
const options = {model:p.model, max_output_tokens:64, temperature:0,
  reasoning:{effort:'none'}, store:true};
const input = [...history, {role:'user', content:
  'Use the read_release result in the history. Reply only with its revision integer.'}];
const count = await owner.responses.inputTokens.count({model:p.model, input});
assert.ok(Number.isInteger(count.input_tokens) && count.input_tokens > 0);
const created = await owner.responses.create({...options, input});
const answer = created.output_text.trim();
assert.equal(created.status, 'completed');
assert.equal(answer, String(revision));
const executed = response => response.output.filter(x =>
  ['web_search_call','code_interpreter_call','function_call'].includes(x.type));
assert.equal(executed(created).length, 0);
const query = {order:'asc', limit:30,
  include:['web_search_call.action.sources','code_interpreter_call.outputs']};
async function readOriginal(id) {
  const items = (await owner.responses.inputItems.list(id, query)).data;
  assert.ok(items.length >= history.length+1);
  for (const [i, original] of history.entries()) {
    if (i < 4) assert.deepEqual(items[i], original);
    else for (const field of Object.keys(original))
      assert.deepEqual(items[i][field], original[field]);
  }
  return items;
}
const before = await readOriginal(created.id);
await assert.rejects(peer.responses.inputItems.list(created.id, query), e => e.status === 404);
const follow = await owner.responses.create({...options, previous_response_id:created.id,
  input:'Now answer a separate question. What is 6 times 7? Reply with the integer only.'});
assert.equal(follow.status,'completed');
assert.equal(follow.output_text.trim(),'42');
assert.equal(executed(follow).length, 0);
const inherited = await readOriginal(follow.id);
assert.deepEqual(inherited.slice(0,before.length),before);
assert.deepEqual(await readOriginal(created.id),before);
for (const item of [{...failed,action:null},{...interpreting,status:'searching'}]) {
  await assert.rejects(owner.responses.inputTokens.count({model:p.model,input:[item]}),
    e => e.status === 400 && e.error?.param?.startsWith('input[0]'));
}
assert.equal(calls.length,9);
process.stdout.write(JSON.stringify({sdk:version, calls, tokens:count.input_tokens,
  historical_public_items:history.length, captured_native_items:2, original:created.id,
  continuation:follow.id, release:revision, first_answer:answer,
  follow_answer:follow.output_text.trim(), new_tool_output_items:0,
  preserved_input_items:before.length, inherited_input_items:inherited.length,
  independent_client_call_id:fn.call_id, peer_status:404, invalid_statuses:[400,400]}));

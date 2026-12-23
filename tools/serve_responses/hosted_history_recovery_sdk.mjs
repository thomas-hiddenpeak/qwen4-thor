import assert from 'node:assert/strict';
import {createHash} from 'node:crypto';
import {readFileSync, writeFileSync} from 'node:fs';
import {join} from 'node:path';
import {loadSdk} from '../serve_protocol/sdk.mjs';

let raw = '';
for await (const part of process.stdin) {
  raw += part;
  assert.ok(Buffer.byteLength(raw) <= 131072);
}
const p = JSON.parse(raw);
const root = new URL(p.base);
assert.equal(root.protocol, 'http:');
assert.equal(root.hostname, '127.0.0.1');
assert.ok(['prepare', 'restore'].includes(p.mode));
const {OpenAI, version} = loadSdk(p.sdk, '7.47.0');
const calls = [];
async function transport(request, init) {
  const uri = new URL(request.url ?? request);
  assert.equal(uri.origin, root.origin);
  assert.ok(uri.pathname.startsWith('/v1/') && calls.length < 9);
  const response = await fetch(request, init);
  const wire = Buffer.from(await response.clone().arrayBuffer());
  assert.ok(wire.length > 0 && wire.length <= 524288);
  const file = p.mode + '-http-' + String(calls.length+1).padStart(2, '0') + '.wire';
  writeFileSync(join(p.output, file), wire, {flag:'wx', mode:0o600});
  calls.push({method:init?.method ?? 'GET', path:uri.pathname, status:response.status,
    wire:file, sha256:createHash('sha256').update(wire).digest('hex')});
  return response;
}
const client = key => new OpenAI({baseURL:p.base, apiKey:key, maxRetries:0,
  timeout:45000, fetch:transport});
const owner = client(p.key), peer = client(p.peer);
const listing = {order:'asc', limit:50,
  include:['code_interpreter_call.outputs', 'web_search_call.action.sources']};
const prefix = p.seed.input;
assert.equal(prefix.length, 7);
assert.equal(prefix[0].code, null);
assert.equal(prefix[2].status, 'failed');
assert.equal(Object.hasOwn(prefix[2], 'action'), false);
assert.equal(prefix[3].status, 'interpreting');
assert.equal(prefix[4].call_id, 'history_python_0');
assert.equal(prefix[5].call_id, prefix[4].call_id);
const historic = JSON.parse(prefix[5].output).revision;
assert.equal(p.seed.answer, String(historic));

async function inputItems(id) {
  const page = await owner.responses.inputItems.list(id, listing);
  assert.equal(page.has_more, false);
  assert.deepEqual(page.data.slice(0, 4), prefix.slice(0, 4));
  for (let i = 4; i < 7; i++) {
    for (const name of Object.keys(prefix[i])) assert.deepEqual(page.data[i][name], prefix[i][name]);
  }
  return page.data;
}
const functionTool = {type:'function', name:'read_release', description:'Read the current registered q4t release revision.',
  parameters:{type:'object', properties:{}, required:[], additionalProperties:false}, strict:true};
const instructions = 'Use read_release for the current q4t release. Answer only with the integer from its most recent tool result.';
const fixed = {model:p.model, instructions, tools:[functionTool], reasoning:{effort:'none'}};
const generation = {max_output_tokens:64, store:true, temperature:0};
const hosted = r => r.output.filter(i => ['code_interpreter_call','web_search_call'].includes(i.type));
const realCall = r => {
  assert.equal(r.status, 'completed');
  assert.equal(hosted(r).length, 0);
  const found = r.output.filter(i => i.type === 'function_call');
  assert.equal(found.length, 1);
  const item = found[0];
  assert.equal(item.name, 'read_release');
  assert.equal(item.status, 'completed');
  assert.deepEqual(JSON.parse(item.arguments), {});
  assert.ok(item.id && item.call_id && item.call_id !== prefix[4].call_id);
  return item;
};
const report = {sdk:version, mode:p.mode, seed:p.seed.id, historicRevision:historic,
  toolExecutions:0, newHostedCalls:0};
if (p.mode === 'prepare') {
  const seed = await owner.responses.retrieve(p.seed.id);
  assert.equal(seed.status, 'completed');
  assert.equal(seed.output_text.trim(), String(historic));
  assert.equal((await inputItems(seed.id)).length, 7);
  await assert.rejects(peer.responses.inputItems.list(seed.id, listing), e => e.status === 404);
  const next = await owner.responses.create({...fixed, ...generation, previous_response_id:seed.id,
    tool_choice:{type:'function', name:'read_release'}, input:'Call read_release to look up the current registered project revision.'});
  const item = realCall(next);
  const persisted = await owner.responses.retrieve(next.id);
  assert.deepEqual(realCall(persisted), item);
  const inputs = await inputItems(next.id);
  assert.ok(inputs.length >= 9);
  Object.assign(report,{id:next.id, call:item.call_id, item:item.id, inputCount:inputs.length, peerStatus:404});
  assert.equal(calls.length,6);
} else {
  const old = await owner.responses.retrieve(p.previous.id);
  const item = realCall(old);
  assert.equal(item.id, p.previous.item);
  assert.equal(item.call_id, p.previous.call);
  const before = await inputItems(old.id);
  assert.equal(before.length,p.previous.inputCount);
  await assert.rejects(peer.responses.retrieve(old.id), e => e.status === 404);
  const bytes = readFileSync(p.receipt);
  assert.equal(createHash('sha256').update(bytes).digest('hex'), p.receiptSha256);
  const revision = JSON.parse(bytes).state.policy.revision;
  assert.equal(revision, p.revision);
  assert.notEqual(revision, historic);
  report.toolExecutions++;
  const result = {type:'function_call_output', call_id:item.call_id, output:JSON.stringify({revision})};
  const request = {...fixed, previous_response_id:old.id, tool_choice:'none', input:[result]};
  const count = await owner.responses.inputTokens.count(request);
  assert.ok(Number.isInteger(count.input_tokens) && count.input_tokens > 0);
  const filled = await owner.responses.create({...request,...generation});
  assert.equal(filled.status, 'completed');
  assert.equal(filled.previous_response_id, old.id);
  assert.equal(filled.output_text.trim(), String(revision));
  assert.equal(filled.usage.input_tokens,count.input_tokens);
  assert.equal(hosted(filled).length, 0);
  assert.equal(filled.output.filter(i=>i.type==='function_call').length, 0);
  const inputs = await inputItems(filled.id);
  assert.deepEqual(inputs.slice(0,before.length), before);
  assert.equal(inputs.filter(i=>i.type==='function_call' && i.call_id===item.call_id).length,1);
  const outputs = inputs.filter(i=>i.type==='function_call_output' && i.call_id===item.call_id);
  assert.equal(outputs.length,1);
  assert.equal(outputs[0].output,result.output);
  const seed = await owner.responses.retrieve(p.seed.id);
  assert.equal(seed.output_text.trim(),String(historic));
  Object.assign(report,{id:old.id, call:item.call_id, item:item.id, latest:filled.id,
    answer:filled.output_text.trim(), revision, inputTokens:count.input_tokens,
    inputCount:before.length, continuedInputCount:inputs.length, peerStatus:404});
  assert.equal(calls.length,7);
}
report.calls = calls;
report.requests = calls.length;
process.stdout.write(JSON.stringify(report));

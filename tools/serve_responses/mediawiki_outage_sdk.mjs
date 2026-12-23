// Configured public search in a loopback-only deployment with a real retained index.
import assert from 'node:assert/strict';
import {createHash} from 'node:crypto';
import {loadSdk} from '../../tools/serve_protocol/sdk.mjs';

const chunks = [];
for await (const chunk of process.stdin) chunks.push(chunk);
const plan = JSON.parse(Buffer.concat(chunks));
const {OpenAI, version} = loadSdk(plan.sdk);
const connect = apiKey => new OpenAI({baseURL:plan.base, apiKey, timeout:75000, maxRetries:0});
const owner = connect(plan.key), peer = connect(plan.other);
const include = ['web_search_call.action.sources'];
const web = {...plan.request, stream:plan.phase === 'restore', include,
  tools:plan.request.tools.map(tool => ({...tool, external_web_access:false}))};
assert.ok(web.tools.length === 1 && web.tools[0].type === 'web_search');
assert.equal(web.store, true);
const failedChat = {model:plan.request.model, messages:[{role:'user',content:'q4t isolated provider miss'}],
  web_search_options:{search_context_size:'low'}};
const errorIs = (status,code) => error => error.status === status && error.error?.code === code;
await assert.rejects(owner.chat.completions.create(failedChat), errorIs(503,'web_search_provider_unavailable'));
await assert.rejects(peer.chat.completions.create(failedChat), errorIs(403,'web_search_not_configured'));

const query = 'API:Opensearch';
const marker = '[source](<' + plan.source + '>)';
function answer(response) {
  assert.equal(response.status,'completed');
  const tools = response.output.filter(item => item.type === 'web_search_call');
  assert.equal(tools.length,1);
  assert.equal(tools[0].status,'completed');
  assert.equal(tools[0].action.type,'search');
  assert.deepEqual(tools[0].action.queries,[query]);
  assert.deepEqual(tools[0].action.sources.map(s => s.url),[plan.source]);
  const parts = response.output.filter(item => item.type === 'message').flatMap(item => item.content)
    .filter(part => part.type === 'output_text');
  assert.equal(parts.length,1);
  const part = parts[0];
  assert.ok(part.annotations.length > 0);
  for (const cite of part.annotations) {
    assert.equal(cite.type,'url_citation');
    assert.equal(cite.url,plan.source);
    assert.match(cite.title,/opensearch/i);
    assert.equal(Array.from(part.text).slice(cite.start_index,cite.end_index).join(''),marker);
  }
  const text = part.text.replaceAll(marker,'').trim();
  assert.match(text,/^[\x60*]*search[\x60*]*[.!]?$/i);
  return {text, source:plan.source, citations:part.annotations.length, output:response.output,
    hash:createHash('sha256').update(JSON.stringify(response.output)).digest('hex')};
}

const events = [];
let response;
if (web.stream) {
  for await (const e of await owner.responses.create(web)) events.push(e);
  assert.deepEqual(events.map(e => e.sequence_number),events.map((_,i) => i));
  assert.equal(events.at(-1)?.type,'response.completed');
  response = events.at(-1).response;
} else {
  response = await owner.responses.create(web);
}
const current = answer(response);
const retrieved = await owner.responses.retrieve(response.id,{include});
assert.deepEqual(retrieved.output,response.output);
await assert.rejects(peer.responses.retrieve(response.id),errorIs(404,'object_not_found'));
const initial = plan.previous?.id ?? response.id;
if (plan.previous) assert.notEqual(initial,response.id);
const restored = answer(await owner.responses.retrieve(initial,{include}));
if (plan.previous) {
  assert.deepEqual(restored.output,plan.previous.output);
  await assert.rejects(peer.responses.retrieve(initial),errorIs(404,'object_not_found'));
}
process.stdout.write(JSON.stringify({sdk:version, phase:plan.phase, id:initial, generated:response.id,
  output:restored.output, original_hash:restored.hash, generated_hash:current.hash,
  text:current.text, citations:current.citations, source:current.source, peer:404,
  provider:{status:503,code:'web_search_provider_unavailable'}, foreign_search:403,
  events:events.map(e=>({type:e.type,sequence:e.sequence_number}))}));

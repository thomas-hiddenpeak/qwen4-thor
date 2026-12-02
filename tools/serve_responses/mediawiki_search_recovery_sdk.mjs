// Exercise the original Responses objects and the follow-up through a real gateway.
import assert from 'node:assert/strict';
import {createHash} from 'node:crypto';
import {loadSdk} from '../../tools/serve_protocol/sdk.mjs';

const chunks = [];
for await (const chunk of process.stdin) chunks.push(chunk);
const plan = JSON.parse(Buffer.concat(chunks));
const {OpenAI, version} = loadSdk(plan.sdk);
const connect = apiKey => new OpenAI({baseURL: plan.base, apiKey, timeout: 75_000, maxRetries: 0});
const owner = connect(plan.key);
const peer = connect(plan.other);
const include = ['web_search_call.action.sources'];
const hash = value => createHash('sha256').update(JSON.stringify(value)).digest('hex');
const hidden = error => error.status === 404 && error.error?.code === 'object_not_found';
const origin = await owner.responses.retrieve(plan.parent.id, {include});
assert.equal(origin.status, 'completed');
assert.equal(origin.prompt_cache_retention, 'in_memory');
assert.deepEqual(origin.output, plan.parent.output);
const calls = origin.output.filter(item => item.type === 'web_search_call');
assert.equal(calls.length, 1);
assert.deepEqual(calls[0].action.sources.map(s => s.url), [plan.source]);
const messages = origin.output.filter(item => item.type === 'message');
assert.equal(messages.length, 1);
const [part] = messages[0].content;
const mark = '[source](<' + plan.source + '>)';
assert.ok(part.annotations.length);
for (const c of part.annotations) {
  assert.equal(c.type, 'url_citation');
  assert.equal(c.url, plan.source);
  assert.equal(Array.from(part.text).slice(c.start_index, c.end_index).join(''), mark);
}
const originInputs = await owner.responses.inputItems.list(origin.id);
assert.deepEqual(originInputs.data, plan.parentInputs);
await assert.rejects(peer.responses.retrieve(origin.id), hidden);
await assert.rejects(peer.responses.inputItems.list(origin.id), hidden);

const opts = {model: plan.model, temperature: 0};
let denied;
try {
  await owner.chat.completions.create({...opts, enable_thinking: false, max_completion_tokens: 32,
    messages: [{role: 'user', content: 'Look up the MediaWiki API.'}], web_search_options: {}});
} catch (error) { denied = {status: error.status, code: error.error?.code}; }
assert.deepEqual(denied, {status: 503, code: 'web_search_not_configured'});

let follow, tail = [];
if (plan.phase === 'prepare') {
  follow = await owner.responses.create({...opts, previous_response_id: origin.id, store: true,
    input: 'What was the parameter name in your previous answer? Reply only with that name.',
    max_output_tokens: 64, reasoning: {effort: 'none'}, tools: [], tool_choice: 'none'});
} else {
  assert.equal(plan.phase, 'restore');
  follow = await owner.responses.retrieve(plan.follow.id);
  assert.deepEqual(follow.output, plan.follow.output);
  const stream = await owner.responses.retrieve(origin.id, {include, stream: true,
    starting_after: plan.last_sequence - 2, include_obfuscation: false});
  for await (const event of stream) tail.push(event);
  assert.deepEqual(tail.map(e => e.sequence_number), [plan.last_sequence-1, plan.last_sequence]);
  assert.equal(tail.at(-1).type, 'response.completed');
  assert.equal(tail.at(-1).response.id, origin.id);
  assert.equal(tail.at(-1).response.prompt_cache_retention, origin.prompt_cache_retention);
  assert.deepEqual(tail.at(-1).response.output, origin.output);
}
assert.equal(follow.status, 'completed');
assert.equal(follow.previous_response_id, origin.id);
assert.equal(follow.output.some(x => x.type === 'web_search_call'), false);
const answer = follow.output.filter(x => x.type === 'message').flatMap(x => x.content)
  .filter(x => x.type === 'output_text').map(x => x.text).join('').trim();
assert.match(answer, /^[\x60*]*search[\x60*]*[.!]?$/i);
const own = await owner.responses.inputItems.list(follow.id);
assert.ok(own.data.some(i => i.role === 'user'));
await assert.rejects(peer.responses.retrieve(follow.id), hidden);
await assert.rejects(peer.responses.inputItems.list(follow.id), hidden);
process.stdout.write(JSON.stringify({sdk: version, cache_retention: origin.prompt_cache_retention, id: follow.id, parent_id: origin.id,
  output: follow.output, answer, source: plan.source, citations: part.annotations.length,
  parent_output_sha256: hash(origin.output), input_ids: originInputs.data.map(i => i.id),
  follow_inputs: own.data.map(i => i.id), denied, peer_reads: [404,404,404,404],
  tail: tail.map(e => ({type: e.type, sequence: e.sequence_number}))}));

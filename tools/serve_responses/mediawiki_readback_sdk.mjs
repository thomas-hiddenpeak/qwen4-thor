// Verify a prior Wiki response and its newly retained continuation without generating another answer.
import assert from 'node:assert/strict';
import {loadSdk} from '../../tools/serve_protocol/sdk.mjs';

const data = [];
for await (const part of process.stdin) data.push(part);
const plan = JSON.parse(Buffer.concat(data));
const {OpenAI, version} = loadSdk(plan.sdk, plan.node_version);
const connect = apiKey => new OpenAI({apiKey, baseURL: plan.base, timeout: 30_000, maxRetries: 0});
const owner = connect(plan.key), peer = connect(plan.other);
const include = ['web_search_call.action.sources'];
const original = await owner.responses.retrieve(plan.parent.id, {include});
const follow = await owner.responses.retrieve(plan.follow.id);
assert.equal(original.status, 'completed');
assert.equal(follow.status, 'completed');
assert.equal(follow.previous_response_id, original.id);
assert.equal(original.prompt_cache_retention, 'in-memory');
assert.equal(follow.prompt_cache_retention, original.prompt_cache_retention);
assert.deepEqual(original.output, plan.parent.output);
assert.deepEqual(follow.output, plan.follow.output);
const page = await owner.responses.inputItems.list(original.id);
assert.deepEqual(page.data, plan.parentInputs);
await assert.rejects(peer.responses.retrieve(follow.id), e => e.status === 404 && e.error?.code === 'object_not_found');
const tail = [];
if (plan.phase === 'restore') {
  let seenTerminal = false;
  const stream = await owner.responses.retrieve(original.id, {include, stream: true, starting_after: plan.last_sequence-2});
  for await (const event of stream) {
    tail.push(event.sequence_number);
    if (event.type === 'response.completed') {
      seenTerminal = true;
      assert.equal(event.response.id, original.id);
      assert.equal(event.response.prompt_cache_retention, original.prompt_cache_retention);
      assert.deepEqual(event.response.output, original.output);
    }
  }
  assert.ok(seenTerminal);
  assert.deepEqual(tail, [plan.last_sequence-1,plan.last_sequence]);
}
const answer = follow.output.filter(x => x.type === 'message').flatMap(x => x.content)
  .filter(x => x.type === 'output_text').map(x => x.text).join('').trim();
process.stdout.write(JSON.stringify({sdk: version, cache_retention: original.prompt_cache_retention, id: follow.id, parent_id: original.id,
  inputs: page.data.map(x => x.id), peer: 404, answer, tail}));

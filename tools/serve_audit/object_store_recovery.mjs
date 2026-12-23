// Exercise the public API before and after releasing the isolated object volume.
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {loadSdk} from '../serve_protocol/sdk.mjs';

const plan = JSON.parse(readFileSync(0, 'utf8'));
const base = new URL(plan.base);
assert.equal(base.origin, 'https://127.0.0.1:' + base.port);
assert.equal(base.pathname, '/v1');
assert.ok(['full', 'recovered'].includes(plan.phase));
const {OpenAI, version} = loadSdk(plan.sdk);
const requests = [];
const client = new OpenAI({
  baseURL: base.href, apiKey: plan.key, timeout: 45000, maxRetries: 0,
  fetch: async (input, init) => {
    const url = new URL(input.url ?? input);
    assert.equal(url.origin, base.origin);
    assert.ok(/^\/v1\/(chat\/completions|responses(?:\/resp_[\w-]+)?|conversations(?:\/conv_[\w-]+)?)$/.test(url.pathname));
    assert.ok(requests.length < 7);
    const response = await fetch(input, init);
    const id = response.headers.get('x-request-id');
    assert.ok(id && !requests.some(row => row.id === id));
    requests.push({path: url.pathname, status: response.status, id});
    return response;
  },
});

const question = 'What is 17 plus 25? Reply with the integer only.';
const result = {version, phase: plan.phase, requests};
if (plan.phase === 'full') {
  await assert.rejects(
    client.conversations.create({metadata: {stage: 'disk-full'}}),
    error => {
      result.storageError = error.code;
      return error.status === 503 && ['object_io_error', 'object_recovery_backoff',
        'object_cleanup_pending'].includes(error.code);
    });
  const chat = await client.chat.completions.create({
    model: plan.model, messages: [{role: 'user', content: question}],
    temperature: 0, reasoning_effort: 'none', max_completion_tokens: 48, store: false,
  });
  result.answer = chat.choices[0].message.content.trim();
  assert.equal(result.answer, '42');
  assert.equal(chat.choices[0].finish_reason, 'stop');
  assert.deepEqual(requests.map(row => row.status), [503, 200]);
} else {
  const metadata = {stage: 'space-restored'};
  const conversation = await client.conversations.create({metadata});
  const read = await client.conversations.retrieve(conversation.id);
  assert.equal(read.id, conversation.id);
  assert.deepEqual(read.metadata, metadata);
  const generated = await client.responses.create({
    model: plan.model, input: question, store: true, temperature: 0,
    max_output_tokens: 48, reasoning: {effort: 'none'},
  });
  assert.equal(generated.status, 'completed');
  result.answer = generated.output_text.trim();
  assert.equal(result.answer, '42');
  const saved = await client.responses.retrieve(generated.id);
  assert.equal(saved.status, 'completed');
  assert.deepEqual(saved.output, generated.output);
  result.conversation = read.id;
  result.storedResponse = saved.id;
  assert.equal(requests.length, 4);
  assert.ok(requests.every(row => row.status >= 200 && row.status < 300));
}
console.log(JSON.stringify(result));

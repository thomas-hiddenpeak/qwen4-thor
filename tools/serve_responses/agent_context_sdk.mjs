import assert from 'node:assert/strict';
import {createHash} from 'node:crypto';
import {loadSdk} from '../serve_protocol/sdk.mjs';

let raw = '';
for await (const bytes of process.stdin) {
  raw += bytes;
  assert.ok(Buffer.byteLength(raw) <= 16384);
}
const plan = JSON.parse(raw);
const base = new URL(plan.base);
assert.equal(base.origin, 'https://127.0.0.1:' + base.port);
assert.equal(base.pathname, '/v1');
assert.ok(Number.isInteger(plan.context) && plan.context >= 512 && plan.context <= 8192);
const {OpenAI, version} = loadSdk(plan.sdk, '7.47.0');
const calls = [];
const beta = 'responses_multi_agent=v1';
const client = new OpenAI({
  baseURL: base.href, apiKey: plan.key, maxRetries: 0, timeout: 45000,
  defaultHeaders: {'OpenAI-Beta': beta},
  fetch: async (request, init) => {
    const url = new URL(request.url ?? request);
    assert.equal(url.origin, base.origin);
    assert.ok((url.pathname.startsWith('/v1/responses') ||
      url.pathname === '/v1/chat/completions') && calls.length < 8);
    const response = await fetch(request, init);
    const id = response.headers.get('x-request-id');
    assert.ok(id && !calls.some(row => row.id === id));
    calls.push({id, path: url.pathname, status: response.status});
    return response;
  },
});

const text = ' x'.repeat(plan.context + 512);
const pair = [
  {type: 'multi_agent_call', action: 'list_agents', call_id: 'archived-list', arguments: '{}'},
  {type: 'multi_agent_call_output', action: 'list_agents', call_id: 'archived-list',
    output: [{type: 'output_text', annotations: [], text}]},
];
const latest = {role: 'user', content: 'What is 17 plus 25? Reply with the integer only.'};
const input = [...pair, latest];
const create = (items, truncation, store = false) => client.responses.create({
  model: plan.model, max_output_tokens: 48, reasoning: {effort: 'none'},
  temperature: 0, store, truncation, input: items,
});
const errors = {};
async function expectError(name, operation, check) {
  await assert.rejects(operation, err => {
    errors[name] = {status: err.status, code: err.code, param: err.param};
    return err instanceof OpenAI.BadRequestError && check(err);
  });
}

await expectError('disabled', create(input, 'disabled'), err => err.code === 'context_length_exceeded' && err.param === 'input');
const answer = await create(input, 'auto', true);
assert.equal(answer.status, 'completed');
assert.equal(answer.output_text.trim(), '42');
assert.ok(answer.output.every(item => ['message', 'reasoning'].includes(item.type)));
assert.ok(answer.usage.input_tokens > 0 && answer.usage.input_tokens < plan.context);

const saved = await client.responses.inputItems.list(answer.id, {order: 'asc', limit: 10});
assert.deepEqual([saved.has_more, saved.data.length], [false, 3]);
for (const [i, item] of pair.entries()) {
  for (const key of ['type', 'action', 'call_id']) assert.equal(saved.data[i][key], item[key]);
}
assert.equal(saved.data[0].arguments, pair[0].arguments);
assert.equal(saved.data[1].output[0].text, text);
assert.equal(saved.data[2].role, 'user');
assert.ok(saved.data[2].content === latest.content ||
  saved.data[2].content?.[0]?.text === latest.content);

await expectError('active', create(pair, 'auto'), err => err.code === 'context_length_exceeded' && err.param === 'input');
await expectError('mismatch', create([pair[0], {...pair[1], call_id: 'different'}, latest], 'auto'),
  err => err.param === 'input[1].call_id' && err.code !== 'context_length_exceeded');
await expectError('input_count', client.responses.inputTokens.count({model: plan.model, input}),
  err => err.code === 'context_length_exceeded' && err.param === 'input');
await expectError('chat', client.chat.completions.create({
  model: plan.model, messages: [{role: 'user', content: text}], max_completion_tokens: 16,
}), err => err.code === 'context_length_exceeded' && err.param === 'messages');
await expectError('output_limit', client.responses.create({
  model: plan.model, input: 'short', max_output_tokens: plan.clientOutputLimit + 1,
}), err => err.code === 'client_output_limit_exceeded' && err.param === 'max_output_tokens');
assert.deepEqual(calls.map(row => row.status), [400, 200, 200, 400, 400, 400, 400, 400]);
console.log(JSON.stringify({version, beta, calls, errors, answer: answer.output_text.trim(),
  retained_input_tokens: answer.usage.input_tokens, stored_items: saved.data.length,
  historical_output_sha256: createHash('sha256').update(text).digest('hex')}));

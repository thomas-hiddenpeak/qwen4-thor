import assert from 'node:assert/strict';
import {createHash} from 'node:crypto';
import {writeFileSync} from 'node:fs';
import {join} from 'node:path';
import {loadSdk} from '../serve_protocol/sdk.mjs';

let raw = '';
for await (const part of process.stdin) {
  raw += part;
  assert.ok(Buffer.byteLength(raw) <= 16384);
}
const plan = JSON.parse(raw);
const root = new URL(plan.base);
assert.equal(root.origin, 'http://127.0.0.1:' + root.port);
assert.equal(root.pathname, '/v1');
assert.ok(['prepare', 'restore'].includes(plan.mode));
assert.ok(Number.isInteger(plan.outputLimit) && plan.outputLimit > 0);
const {OpenAI, version} = loadSdk(plan.sdk, '7.47.0');
const calls = [];
const client = new OpenAI({
  apiKey: plan.key, baseURL: root.href, maxRetries: 0, timeout: 20000,
  defaultHeaders: {'OpenAI-Beta': 'responses_multi_agent=v1'},
  fetch: async (request, init) => {
    const url = new URL(request.url ?? request);
    assert.equal(url.origin, root.origin);
    assert.ok(calls.length < 2);
    const response = await fetch(request, init);
    const id = response.headers.get('x-request-id');
    assert.ok(id && !calls.some(call => call.id === id));
    const bytes = Buffer.from(await response.clone().arrayBuffer());
    assert.ok(bytes.length > 0 && bytes.length <= 16384);
    const body = JSON.parse(bytes);
    const wire = plan.mode + '-budget-' + (calls.length + 1) + '.wire';
    writeFileSync(join(plan.output, wire), bytes, {flag: 'wx', mode: 0o600});
    calls.push({id, wire, path: url.pathname, status: response.status,
      sha256: createHash('sha256').update(bytes).digest('hex'),
      code: body.error?.code ?? null, param: body.error?.param ?? null});
    return response;
  },
});
async function rejected(result, param, code) {
  await assert.rejects(result, e => e instanceof OpenAI.BadRequestError &&
    e.status === 400 && e.param === param && (!code || e.code === code));
  assert.equal(calls.at(-1).param, param);
}

let inputTokens = null;
if (plan.mode === 'prepare') {
  await rejected(client.chat.completions.create({
    model: plan.model, messages: [{role: 'user',
      content: [{video_frames: ['a', {url: false}]}]}],
  }), 'messages[0].content[0].video_frames[1].url');
  await rejected(client.responses.create({model: plan.model, input: 'short',
    max_output_tokens: plan.outputLimit + 1}), 'max_output_tokens',
    'client_output_limit_exceeded');
} else {
  const call = {type: 'multi_agent_call', action: 'list_agents',
    call_id: 'stored-agent-list', arguments: '{}'};
  const output = {type: 'multi_agent_call_output', action: 'list_agents',
    call_id: call.call_id, output: [{type: 'output_text', text: '[]', annotations: []}]};
  const latest = {role: 'user', content: 'What is 17 plus 25?'};
  const count = input => client.responses.inputTokens.count({model: plan.model, input});
  await rejected(count([call, {...output, call_id: 'wrong-agent-list'}, latest]),
    'input[1].call_id', 'invalid_request');
  const valid = await count([call, output, latest]);
  assert.ok(Number.isInteger(valid.input_tokens) && valid.input_tokens > 0);
  inputTokens = valid.input_tokens;
}
assert.deepEqual(calls.map(c => c.status), plan.mode === 'prepare' ? [400, 400] : [400, 200]);
process.stdout.write(JSON.stringify({sdk: version, mode: plan.mode, calls, inputTokens}));

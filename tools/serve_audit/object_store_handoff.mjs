import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';

import {loadSdk} from '../serve_protocol/sdk.mjs';

const plan = JSON.parse(readFileSync(0, 'utf8'));
const {OpenAI, version} = loadSdk(plan.sdk, '7.47.0');
const requests = [];

function client(key) {
  return new OpenAI({
    apiKey: key, baseURL: plan.base, maxRetries: 0, timeout: 90000,
    fetch: async (input, init) => {
      const url = new URL(input instanceof Request ? input.url : input);
      const response = await fetch(input, init);
      const id = response.headers.get('x-request-id');
      assert.ok(id && !requests.some(row => row.id === id));
      requests.push({path: url.pathname, status: response.status, id});
      return response;
    },
  });
}

const owner = client(plan.alpha);
const result = {phase: plan.phase, version, requests};
const question = 'What is 17 plus 25? Reply with the integer only.';
if (plan.phase === 'primary') {
  const conversation = await owner.conversations.create({metadata: {source: 'old-format-recovery'}});
  const read = await owner.conversations.retrieve(conversation.id);
  assert.equal(read.id, conversation.id);
  assert.deepEqual(read.metadata, conversation.metadata);
  const response = await owner.responses.create({
    model: plan.model, input: question, temperature: 0, reasoning: {effort: 'none'},
    store: true, max_output_tokens: 48,
  });
  assert.equal(response.status, 'completed');
  assert.equal(response.output_text.trim(), '42');
  const saved = await owner.responses.retrieve(response.id);
  assert.deepEqual(saved.output, response.output);
  Object.assign(result, {conversation: read.id, metadata: read.metadata,
    response: saved.id, output: saved.output, answer: response.output_text.trim()});
  assert.deepEqual(requests.map(row => row.status), [200, 200, 200, 200]);
} else {
  assert.equal(plan.phase, 'fallback');
  const current = plan.primary;
  const conversation = await owner.conversations.retrieve(current.conversation);
  assert.equal(conversation.id, current.conversation);
  assert.deepEqual(conversation.metadata, current.metadata);
  const saved = await owner.responses.retrieve(current.response);
  assert.equal(saved.id, current.response);
  assert.deepEqual(saved.output, current.output);
  const history = await owner.responses.retrieve(plan.history.id);
  assert.equal(history.id, plan.history.id);
  assert.equal(history.status, 'completed');
  assert.deepEqual(history.output, plan.history.output);
  const text = history.output.flatMap(item => item.content ?? [])
    .filter(item => item.type === 'output_text').map(item => item.text).join('').trim();
  assert.equal(text, plan.history.answer);
  await assert.rejects(client(plan.beta).responses.retrieve(plan.history.id),
    error => error.status === 404);
  const chat = await owner.chat.completions.create({
    model: plan.model, messages: [{role: 'user', content: question}],
    temperature: 0, reasoning_effort: 'none', store: false, max_completion_tokens: 48,
  });
  assert.equal(chat.choices[0].finish_reason, 'stop');
  const answer = chat.choices[0].message.content.trim();
  assert.equal(answer, '42');
  Object.assign(result, {conversation: conversation.id, response: saved.id,
    historicalResponse: history.id, historicalAnswer: text, peerStatus: 404, answer});
  assert.deepEqual(requests.map(row => row.status), [200, 200, 200, 404, 200]);
}
console.log(JSON.stringify(result));


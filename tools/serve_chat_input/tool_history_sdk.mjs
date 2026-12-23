// Exercise typed tool-history errors and a real release-record lookup on one server.
import assert from 'node:assert/strict';
import { createHash } from 'node:crypto';
import { readFileSync, writeFileSync } from 'node:fs';
import { join } from 'node:path';
import { loadSdk } from '../serve_protocol/sdk.mjs';

const config = JSON.parse(readFileSync(0, 'utf8'));
const { OpenAI, version } = loadSdk(config.sdk, '7.47.0');
const base = new URL(config.base);
assert.equal(base.protocol, 'https:');
assert.equal(base.pathname, '/v1');
const calls = [];
const digest = bytes => createHash('sha256').update(bytes).digest('hex');

async function transport(input, init) {
  const req = new Request(input, init);
  assert.equal(req.url, base.href + '/chat/completions');
  assert.equal(req.method, 'POST');
  assert.ok(calls.length < 9);
  const request = await req.clone().text();
  const response = await fetch(req, { redirect: 'error' });
  const bytes = Buffer.from(await response.clone().arrayBuffer());
  assert.ok(bytes.length > 0 && bytes.length < 256 * 1024);
  const trace = response.headers.get('x-request-id');
  assert.match(trace, /^req-[0-9a-f]{32}$/);
  const prefix = join(config.output, 'exchange-' + (calls.length + 1));
  writeFileSync(prefix + '.request.json', request, { flag: 'wx', mode: 0o600 });
  writeFileSync(prefix + '.wire', bytes, { flag: 'wx', mode: 0o600 });
  calls.push({ trace, status: response.status, method: req.method,
    path: new URL(req.url).pathname, content_type: response.headers.get('content-type'),
    response_sha256: digest(bytes), request_sha256: digest(request) });
  return response;
}

const client = new OpenAI({ apiKey: config.key, baseURL: base.href,
  fetch: transport, maxRetries: 0, timeout: 45000 });
const ask = request => client.chat.completions.create({
  model: config.model, temperature: 0, reasoning_effort: 'none',
  max_completion_tokens: 96, store: false, ...request });
const user = { role: 'user', content: 'Read the registered release.' };
const call = id => ({ id, type: 'function', function: { name: 'lookup', arguments: '{}' } });
const assistant = (...tool_calls) => ({ role: 'assistant', content: null, tool_calls });
const result = id => ({ role: 'tool', tool_call_id: id, content: 'ok' });
const defects = [
  [[user, { role: 'assistant', tool_calls: 42 }], 'messages[1].tool_calls'],
  [[user, assistant({ id: 'a', type: 'function', function: {} })],
    'messages[1].tool_calls[0].function.name'],
  [[user, assistant({ ...call('a'), function: { name: 'lookup', 'x.y[1]': 0 } })],
    'messages[1].tool_calls[0].function["x.y[1]"]'],
  [[user, assistant({ id: 'a', type: 'custom', custom: { name: 'lookup', input: false } })],
    'messages[1].tool_calls[0].custom.input'],
  [[user, assistant(call('a')), result('other')], 'messages[2].tool_call_id'],
  [[user, assistant(call('a'), call('b')), result('a')], 'messages[1].tool_calls[1].id'],
];
for (const [messages, param] of defects) {
  await assert.rejects(ask({ messages }), error => {
    assert.ok(error instanceof OpenAI.BadRequestError);
    assert.equal(error.status, 400);
    assert.equal(error.type, 'invalid_request_error');
    assert.equal(error.code, 'invalid_request');
    assert.equal(error.param, param);
    assert.equal(error.requestID, calls.at(-1).trace);
    return true;
  });
}

const name = 'read_project_release';
const tools = [{ type: 'function', function: { name,
  description: 'Read the project registration receipt for a released change.',
  strict: true, parameters: { type: 'object', properties: {
    record: { type: 'string', enum: ['files_expiration'] } },
  required: ['record'], additionalProperties: false } } }];
const question = { role: 'user', content: 'Look up the files_expiration project release. ' +
  'Return its integer publication revision and its exact desired service state.' };
const answer = await ask({ messages: [question], tools,
  tool_choice: { type: 'function', function: { name } } });
assert.equal(answer.choices.length, 1);
assert.equal(answer.choices[0].finish_reason, 'tool_calls');
const message = answer.choices[0].message;
assert.equal(message.tool_calls.length, 1);
const invocation = message.tool_calls[0];
assert.equal(invocation.type, 'function');
assert.equal(invocation.function.name, name);
assert.deepEqual(JSON.parse(invocation.function.arguments), { record: 'files_expiration' });
assert.equal(typeof invocation.id, 'string');
assert.ok(invocation.id.length > 0);

const document = readFileSync(config.document);
assert.equal(digest(document), config.document_sha256);
const publication = JSON.parse(document).publication;
assert.equal(publication.status, 'PASS');
assert.ok(Number.isSafeInteger(publication.publication_revision));
assert.equal(typeof publication.desired, 'string');
const record = { revision: publication.publication_revision, desired: publication.desired };
const messages = [question, { role: 'assistant', content: message.content,
  tool_calls: message.tool_calls }, { role: 'tool', tool_call_id: invocation.id,
  content: JSON.stringify(record) }];
const stream = await ask({ messages, tools, tool_choice: 'none', stream: true,
  stream_options: { include_usage: true }, response_format: { type: 'json_schema',
    json_schema: { name: 'release_record', strict: true, schema: { type: 'object',
      properties: { revision: { type: 'integer' }, desired: { type: 'string' } },
      required: ['revision', 'desired'], additionalProperties: false } } } });
let text = '';
const finishes = [];
const streamIds = new Set();
let usage;
for await (const event of stream) {
  streamIds.add(event.id);
  if (event.usage) usage = event.usage;
  for (const choice of event.choices) {
    assert.ok(!choice.delta.tool_calls?.length);
    text += choice.delta.content ?? '';
    if (choice.finish_reason) finishes.push(choice.finish_reason);
  }
}
assert.deepEqual(finishes, ['stop']);
assert.equal(streamIds.size, 1);
assert.ok(usage?.completion_tokens > 0);
assert.deepEqual(JSON.parse(text), record);
const answer42 = await ask({ messages: [{ role: 'user',
  content: 'What is 17 plus 25? Reply with the integer only.' }] });
assert.equal(answer42.choices[0].finish_reason, 'stop');
assert.equal(answer42.choices[0].message.content.trim(), '42');
assert.deepEqual(calls.map(x => x.status), [400,400,400,400,400,400,200,200,200]);
assert.equal(new Set(calls.map(x => x.trace)).size, 9);
console.log(JSON.stringify({ version, calls, error_params: defects.map(x => x[1]),
  execution_count: 1, tool_call_id: invocation.id, arguments: invocation.function.arguments,
  document_sha256: digest(document), record, streamed_result: JSON.parse(text),
  stream_finish: finishes, usage, independent_chat: '42' }));

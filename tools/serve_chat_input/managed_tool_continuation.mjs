// Continue a real, pending Chat function call through the managed fallback.
import assert from 'node:assert/strict';
import { createHash } from 'node:crypto';
import { readFileSync, writeFileSync } from 'node:fs';
import { join } from 'node:path';
import { pathToFileURL } from 'node:url';

const cfg = JSON.parse(readFileSync(0, 'utf8'));
const { loadSdk } = await import(pathToFileURL(cfg.loader));
const { OpenAI, version } = loadSdk(cfg.sdk, '7.47.0');
const base = new URL(cfg.base);
assert.equal(base.protocol, 'http:');
assert.equal(base.hostname, '127.0.0.1');
assert.equal(base.pathname, '/v1');
assert.ok(['primary', 'fallback'].includes(cfg.phase));
const digest = data => createHash('sha256').update(data).digest('hex');
const requests = [];
const inputs = nr => JSON.parse(readFileSync(join(cfg.templateDir, 'exchange-' + nr + '.request.json')));
async function capture(input, init) {
  const req = new Request(input, init);
  const url = new URL(req.url);
  assert.equal(url.origin, base.origin);
  assert.equal(url.pathname, '/v1/chat/completions');
  assert.equal(req.method, 'POST');
  assert.ok(requests.length < 2);
  const body = Buffer.from(await req.clone().arrayBuffer());
  const res = await fetch(req, {redirect:'error'});
  const data = Buffer.from(await res.clone().arrayBuffer());
  const id = res.headers.get('x-request-id');
  assert.match(id, /^req-[0-9a-f]{32}$/);
  assert.ok(body.length > 0 && body.length < 256 * 1024 && data.length > 0 && data.length < 256 * 1024);
  const name = join(cfg.out, cfg.phase + '-exchange-' + (requests.length+1));
  writeFileSync(name+'.request.json', body, {flag:'wx',mode:0o600});
  writeFileSync(name+'.wire', data, {flag:'wx',mode:0o600});
  requests.push({id, status:res.status, request_sha256:digest(body), response_sha256:digest(data)});
  return res;
}
const client = new OpenAI({apiKey:cfg.alpha, baseURL:cfg.base, fetch:capture, maxRetries:0, timeout:45000});
const chat = request => client.chat.completions.create(request);
let result;
if (cfg.phase === 'primary') {
  try {
    await chat(inputs(5));
    assert.fail('unknown tool result ID was accepted');
  } catch (error) {
    assert.ok(error instanceof OpenAI.BadRequestError);
    assert.equal(error.param, 'messages[2].tool_call_id');
    assert.equal(error.status, 400);
  }
  const answer = await chat(inputs(7));
  assert.equal(answer.choices.length, 1);
  assert.equal(answer.choices[0].finish_reason, 'tool_calls');
  const message = answer.choices[0].message;
  assert.equal(message.tool_calls.length, 1);
  const call = message.tool_calls[0];
  assert.equal(call.type, 'function');
  assert.equal(call.function.name, 'read_project_release');
  assert.deepEqual(JSON.parse(call.function.arguments), {record:'files_expiration'});
  const bytes = readFileSync(cfg.document);
  assert.equal(digest(bytes), cfg.document_sha256);
  const receipt = JSON.parse(bytes).publication;
  assert.equal(receipt.status, 'PASS');
  const record = {revision:receipt.publication_revision, desired:receipt.desired};
  result = {call_id:call.id, assistant:{role:'assistant',content:message.content,tool_calls:message.tool_calls},
    record, document_sha256:digest(bytes)};
  assert.deepEqual(requests.map(row => row.status), [400, 200]);
} else {
  const primary = cfg.primary;
  assert.equal(primary.phase, 'primary');
  assert.equal(primary.document_sha256, cfg.document_sha256);
  assert.equal(primary.call_id, primary.assistant.tool_calls[0].id);
  const request = inputs(8);
  request.messages = [request.messages[0],primary.assistant,
    {role:'tool',tool_call_id:primary.call_id,content:JSON.stringify(primary.record)}];
  let text = '';
  const finish = [];
  let usage;
  for await (const chunk of await chat(request)) {
    if (chunk.usage) usage = chunk.usage;
    for (const choice of chunk.choices) {
      text += choice.delta.content ?? '';
      if (choice.finish_reason) finish.push(choice.finish_reason);
    }
  }
  assert.deepEqual(finish, ['stop']);
  assert.ok(usage.completion_tokens > 0);
  const value = JSON.parse(text);
  assert.deepEqual(value, primary.record);
  const ordinary = await chat(inputs(9));
  const answer = ordinary.choices[0].message.content.trim();
  assert.equal(answer, '42');
  assert.deepEqual(requests.map(row => row.status), [200, 200]);
  result = {call_id:primary.call_id, output:value, finish, tokens:usage.completion_tokens, answer};
}
assert.equal(requests.length, 2);
console.log(JSON.stringify({phase:cfg.phase, version, ...result, requests}));

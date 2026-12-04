import assert from 'node:assert/strict';
import { createHash } from 'node:crypto';
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { pathToFileURL } from 'node:url';

const cfg = JSON.parse(readFileSync(0, 'utf8'));
const url = new URL(cfg.base);
assert.equal(url.protocol, 'http:');
assert.equal(url.hostname, '127.0.0.1');
assert.equal(url.pathname, '/v1');
const root = resolve(process.argv[2]);
const pkg = JSON.parse(readFileSync(resolve(root, 'package.json')));
assert.equal(pkg.name, 'openai');
assert.equal(pkg.version, cfg.version);
const { default: OpenAI } = await import(pathToFileURL(resolve(root, 'index.mjs')));
const client = new OpenAI({ baseURL: cfg.base, apiKey: 'q4t-loopback', maxRetries: 0, timeout: 8000 });
const results = [];
let tool;
for (const [i, request] of cfg.requests.entries()) {
  if (i < 6) {
    try {
      await client.chat.completions.create(request);
      assert.fail('bad Chat history succeeded');
    } catch (error) {
      assert.ok(error instanceof OpenAI.BadRequestError);
      assert.equal(error.status, 400);
      assert.equal(error.param, cfg.params[i]);
      assert.equal(error.error.param, cfg.params[i]);
      assert.equal(error.code, 'invalid_request');
      results.push({status: 400, exception: error.constructor.name, param: error.param, code: error.code});
    }
  } else if (i === 6) {
    const {choices} = await client.chat.completions.create(request);
    assert.equal(choices.length, 1);
    assert.equal(choices[0].finish_reason, 'tool_calls');
    assert.equal(choices[0].message.tool_calls.length, 1);
    const call = choices[0].message.tool_calls[0];
    assert.equal(call.type, 'function');
    assert.equal(call.function.name, 'read_project_release');
    assert.deepEqual(JSON.parse(call.function.arguments), {record: 'files_expiration'});
    const data = readFileSync(cfg.document);
    assert.equal(createHash('sha256').update(data).digest('hex'), cfg.document_sha256);
    const rec = JSON.parse(data).publication;
    tool = {id: call.id, value: {revision: rec.publication_revision, desired: rec.desired}};
    results.push({status: 200, call_id: call.id, tool: call.function.name, result: tool.value});
  } else if (i === 7) {
    const returned = request.messages.at(-1);
    assert.equal(returned.role, 'tool');
    assert.equal(returned.tool_call_id, tool.id);
    assert.deepEqual(JSON.parse(returned.content), tool.value);
    let text = '';
    let tokens = 0;
    const finish = [];
    for await (const item of await client.chat.completions.create(request)) {
      if (item.usage) tokens = item.usage.completion_tokens;
      for (const choice of item.choices) {
        text += choice.delta.content ?? '';
        if (choice.finish_reason) finish.push(choice.finish_reason);
      }
    }
    assert.deepEqual(finish, ['stop']);
    assert.ok(tokens > 0);
    assert.deepEqual(JSON.parse(text), tool.value);
    results.push({status: 200, finish, output: JSON.parse(text), tokens});
  } else {
    assert.equal(i, 8);
    const {choices} = await client.chat.completions.create(request);
    assert.equal(choices[0].message.content.trim(), '42');
    results.push({status: 200, independent_chat: '42'});
  }
}
console.log(JSON.stringify({sdk: 'node-' + pkg.version, results}));

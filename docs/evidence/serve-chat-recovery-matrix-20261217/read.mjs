import assert from 'node:assert/strict';
import { createHash } from 'node:crypto';
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { pathToFileURL } from 'node:url';

const sdkDir = process.argv[2];
const { default: OpenAI } = await import(pathToFileURL(resolve(sdkDir, 'index.mjs')));
const { version } = JSON.parse(readFileSync(resolve(sdkDir, 'package.json')));
const cases = JSON.parse(readFileSync(0, 'utf8'));

async function project(reply, stream) {
  let text, finish, tool = null;
  if (stream) {
    const frames = [];
    for await (const event of reply) frames.push(event);
    assert.equal(new Set(frames.map(c => c.id)).size, 1);
    reply = frames.at(-1);
    assert.equal(reply.choices.length, 0);
    const parts = frames.flatMap(c => c.choices);
    assert(parts.every(c => c.index === 0));
    finish = parts.at(-1).finish_reason;
    assert(finish && parts.slice(0, -1).every(c => !c.finish_reason));
    text = parts.map(c => c.delta.content ?? '').join('');
    const tools = parts.flatMap(c => c.delta.tool_calls ?? []);
    if (tools.length) {
      assert(tools.every(t => t.index === 0));
      const ids = tools.map(t => t.id).filter(id => id != null);
      assert.equal(ids.length, 1);
      assert.deepEqual(tools.map(t => t.type).filter(Boolean), ['function']);
      tool = [ids[0], tools.map(t => t.function?.name ?? '').join(''),
        tools.map(t => t.function?.arguments ?? '').join('')];
    }
  } else {
    assert.equal(reply.choices.length, 1);
    const [choice] = reply.choices;
    assert.equal(choice.index, 0);
    assert(!choice.message.tool_calls?.length);
    text = choice.message.content;
    finish = choice.finish_reason;
  }
  const { prompt_tokens, completion_tokens, total_tokens } = reply.usage;
  return { id: reply.id, finish, text, tool, usage: [prompt_tokens, completion_tokens, total_tokens] };
}

const lookup_async = {};
for (const [label, record] of Object.entries(cases)) {
  const calls = [];
  const client = new OpenAI({ apiKey: 'fixture', baseURL: 'https://q4t.invalid/v1', maxRetries: 0,
    fetch: async (url, init) => {
      assert.equal(String(url), 'https://q4t.invalid/v1/chat/completions');
      assert.equal(init.method, 'POST');
      const headers = new Headers(init.headers);
      const key = headers.get('idempotency-key');
      assert.equal(key, record.key);
      const body = JSON.parse(init.body);
      assert.equal(body.store, true);
      assert.equal(body.q4t_replay_only, true);
      calls.push({body, key, retry: headers.get('x-stainless-retry-count')});
      return new Response(record.wire, {status: record.status, headers: record.headers});
    } });
  let result;
  try {
    const answer = await client.chat.completions.create(record.body,
      { headers: {'Idempotency-Key': record.key} });
    result = await project(answer, record.body.stream);
  } catch (error) {
    assert(error instanceof OpenAI.ConflictError);
    result = {status: error.status, code: error.code};
  }
  lookup_async[label] = { calls, result, wire: createHash('sha256').update(record.wire).digest('hex') };
}
console.log(JSON.stringify({sdk: 'node-' + version, results: {lookup_async}}));

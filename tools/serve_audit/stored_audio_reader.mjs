import assert from 'node:assert/strict';
import { createHash } from 'node:crypto';
import { mkdirSync, readFileSync, writeFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { pathToFileURL } from 'node:url';

const config = JSON.parse(readFileSync(0, 'utf8'));
const root = resolve(process.argv[2]);
const info = JSON.parse(readFileSync(resolve(root, 'package.json')));
assert.equal(info.name, 'openai');
assert.equal(info.version, config.version);
assert.equal(new URL(config.base).hostname, '127.0.0.1');
const { default: OpenAI } = await import(pathToFileURL(resolve(root, 'index.mjs')));
const sha = bytes => createHash('sha256').update(bytes).digest('hex');
mkdirSync(config.output, {mode: 0o700});
const rows = [], captures = [];

async function observe(input, init) {
  const req = new Request(input, init);
  const url = new URL(req.url);
  assert.equal(url.origin, new URL(config.base).origin);
  assert.ok(rows.length < 3);
  const prefix = resolve(config.output, String(rows.length + 1).padStart(2, '0'));
  const body = Buffer.from(await req.clone().arrayBuffer());
  writeFileSync(prefix + '.request', body, {flag: 'wx'});
  const reply = await fetch(req);
  const row = {method: req.method, path: url.pathname, query: url.search.slice(1),
    status: reply.status, id: reply.headers.get('x-request-id'), body: sha(body)};
  rows.push(row);
  // The SDK consumes the live branch while the second branch records the wire.
  const original = reply.clone();
  captures.push((async () => {
    const chunks = [];
    let size = 0;
    for await (const part of original.body) {
      size += part.byteLength;
      assert.ok(size <= 2 << 20);
      chunks.push(part);
    }
    const raw = Buffer.concat(chunks);
    writeFileSync(prefix + '.wire', raw, {flag: 'wx'});
    row.wire = sha(raw);
  })());
  return reply;
}

const api = apiKey => new OpenAI({apiKey, baseURL: config.base, maxRetries: 0,
  timeout: 75000, fetch: observe});
const owner = api(config.owner), other = api(config.other);
const expected = config.receipt;
const saved = await owner.chat.completions.retrieve(expected.chat_id);
const audio = saved.choices[0].message.audio;
const wav = Buffer.from(audio.data, 'base64');
assert.deepEqual([saved.id, audio.id, audio.transcript, audio.expires_at,
  wav.length, sha(wav)], [expected.chat_id, expected.audio_id, expected.spoken,
  expected.expires_at, expected.wav_bytes, expected.wav_sha256]);
let errorName;
await assert.rejects(other.chat.completions.retrieve(saved.id), error => {
  errorName = error.constructor.name;
  return error instanceof OpenAI.NotFoundError && error.status === 404 &&
    error.code === 'object_not_found';
});
const stream = await owner.chat.completions.create({model: config.model,
  messages: [{role: 'assistant', audio: {id: audio.id}},
    {role: 'user', content: config.follow}], temperature: 0, enable_thinking: false,
  max_completion_tokens: 64, stream: true,
  stream_options: {include_usage: true, include_obfuscation: false}});
const parts = [], finish = [], usage = [];
for await (const event of stream) {
  if (event.usage) usage.push(event.usage.prompt_tokens);
  for (const choice of event.choices) {
    if (choice.delta.content) parts.push(choice.delta.content);
    if (choice.finish_reason) finish.push(choice.finish_reason);
  }
}
assert.equal(parts.join(''), expected.spoken);
assert.ok(parts.length > 1);
assert.deepEqual(finish, ['stop']);
assert.deepEqual(usage, [config.prompt_tokens]);
await Promise.all(captures);
console.log(JSON.stringify({sdk: 'node-' + info.version, error: errorName,
  wav_sha256: sha(wav), wav_bytes: wav.length, chunks: parts.length, finish: finish[0],
  prompt_tokens: usage[0], requests: rows}));

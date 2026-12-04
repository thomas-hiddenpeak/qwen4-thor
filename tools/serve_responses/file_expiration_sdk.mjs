// Check both multipart expiry encodings through one service and two tenant keys.
import assert from 'node:assert/strict';
import { createHash } from 'node:crypto';
import { readFileSync } from 'node:fs';
import { loadSdk } from '../serve_protocol/sdk.mjs';

const config = JSON.parse(readFileSync(0, 'utf8'));
const { OpenAI, version } = loadSdk(config.sdk, '7.47.0');
const document = readFileSync(config.document);
const base = new URL(config.base);
assert.ok(base.protocol === 'https:' && base.pathname === '/v1');
const calls = [];
async function transport(input, init) {
  const request = new Request(input, init);
  const url = new URL(request.url);
  assert.equal(url.origin, base.origin);
  assert.ok(url.pathname.startsWith('/v1/') && calls.length < 8);
  const response = await fetch(request, { redirect: 'error' });
  const trace = response.headers.get('x-request-id');
  assert.match(trace, /^req-[0-9a-f]{32}$/);
  calls.push({ method: request.method, status: response.status, trace });
  return response;
}
const client = key => new OpenAI({ apiKey: key, baseURL: base.href,
  fetch: transport, maxRetries: 0, timeout: 45000 });
const owner = client(config.key);
const peer = client(config.other);
const file = new File([document], 'release-record.json', { type: 'application/json' });
const legacy = await owner.files.create({ file, purpose: 'user_data',
  expires_after: { anchor: 'created_at', seconds: 3600 } });
assert.equal(legacy.expires_at - legacy.created_at, 3600);

function withPolicy(mixed) {
  const form = new FormData();
  form.append('file', file);
  form.append('purpose', 'user_data');
  form.append('expires_after', new Blob([JSON.stringify({ anchor: 'created_at', seconds: 7200 })],
    { type: 'application/json' }));
  if (mixed) form.append('expires_after[seconds]', '7200');
  return transport(base.href + '/files', { method: 'POST', body: form,
    headers: { Authorization: 'Bearer ' + config.key } });
}
const result = await withPolicy(false);
assert.equal(result.status, 200);
const canonical = await result.json();
assert.notEqual(canonical.id, legacy.id);
assert.equal(canonical.expires_at - canonical.created_at, 7200);
assert.deepEqual(await owner.files.retrieve(canonical.id), canonical);
const bytes = Buffer.from(await (await owner.files.content(canonical.id)).arrayBuffer());
assert.deepEqual(bytes, document);
await assert.rejects(peer.files.retrieve(canonical.id), error => error.status === 404);
const mixed = await withPolicy(true);
assert.equal(mixed.status, 400);
assert.equal((await mixed.json()).error.param, 'expires_after');
assert.deepEqual((await owner.files.list()).data.map(item => item.id).sort(),
  [legacy.id, canonical.id].sort());
const chat = await owner.chat.completions.create({ model: config.model,
  messages: [{ role: 'user', content: 'What is 17 plus 25? Reply with the integer only.' }],
  temperature: 0, reasoning_effort: 'none', max_completion_tokens: 48, store: false });
const answer = chat.choices[0].message.content.trim();
assert.equal(answer, '42');
assert.equal(chat.choices[0].finish_reason, 'stop');
assert.deepEqual(calls.map(call => call.status), [200, 200, 200, 200, 404, 400, 200, 200]);
assert.equal(new Set(calls.map(call => call.trace)).size, calls.length);
console.log(JSON.stringify({ version, calls, answer, bytes: bytes.length,
  content_sha256: createHash('sha256').update(bytes).digest('hex'),
  split_ttl: legacy.expires_at - legacy.created_at,
  object_ttl: canonical.expires_at - canonical.created_at, visible_files: 2 }));

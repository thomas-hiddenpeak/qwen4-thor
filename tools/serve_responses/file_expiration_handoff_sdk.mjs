// Read a real file written by the new program across an automatic rollback.
import assert from 'node:assert/strict';
import { createHash } from 'node:crypto';
import { readFileSync } from 'node:fs';
import { pathToFileURL } from 'node:url';

const cfg = JSON.parse(readFileSync(0, 'utf8'));
assert.ok(['primary', 'fallback'].includes(cfg.phase));
const { loadSdk } = await import(pathToFileURL(cfg.loader));
const { OpenAI, version } = loadSdk(cfg.sdk, '7.47.0');
const base = new URL(cfg.base);
assert.equal(base.protocol, 'http:');
assert.equal(base.hostname, '127.0.0.1');
assert.equal(base.pathname, '/v1');
const requests = [];
async function transport(input, init) {
  const request = new Request(input, init);
  const url = new URL(request.url);
  assert.equal(url.origin, base.origin);
  assert.ok(url.pathname.startsWith('/v1/') && requests.length < 5);
  const response = await fetch(request, { redirect: 'error' });
  const id = response.headers.get('x-request-id');
  assert.match(id, /^req-[0-9a-f]{32}$/);
  requests.push({ method: request.method, status: response.status, id });
  return response;
}
const client = key => new OpenAI({ apiKey: key, baseURL: cfg.base, fetch: transport,
  maxRetries: 0, timeout: 45000 });
const owner = client(cfg.alpha);
const content = readFileSync(cfg.document);
const contentHash = createHash('sha256').update(content).digest('hex');
let created;
if (cfg.phase === 'primary') {
  const form = new FormData();
  form.append('file', new File([content], 'service-handoff.json', { type: 'application/json' }));
  form.append('purpose', 'user_data');
  form.append('expires_after', new Blob([JSON.stringify({ anchor: 'created_at', seconds: 7200 })],
    { type: 'application/json' }), 'retention.json');
  const response = await transport(cfg.base + '/files', { method: 'POST', body: form,
    headers: { Authorization: 'Bearer ' + cfg.alpha } });
  assert.equal(response.status, 200);
  created = await response.json();
} else {
  created = cfg.primary.file;
  assert.equal(cfg.primary.phase, 'primary');
  assert.equal(cfg.primary.content_sha256, contentHash);
}
assert.equal(typeof created.id, 'string');
assert.ok(created.id.length > 0);
assert.equal(created.filename, 'service-handoff.json');
assert.equal(created.purpose, 'user_data');
assert.equal(created.bytes, content.length);
assert.equal(created.expires_at - created.created_at, 7200);
assert.deepEqual(await owner.files.retrieve(created.id), created);
const bytes = Buffer.from(await (await owner.files.content(created.id)).arrayBuffer());
assert.deepEqual(bytes, content);
let peerStatus;
if (cfg.phase === 'fallback') {
  await assert.rejects(client(cfg.beta).files.retrieve(created.id), error => {
    peerStatus = error.status;
    return error.status === 404;
  });
  const list = await owner.files.list();
  assert.deepEqual(list.data, [created]);
}
const chat = await owner.chat.completions.create({ model: cfg.model, store: false,
  messages: [{ role: 'user', content: 'What is 17 plus 25? Reply with the integer only.' }],
  temperature: 0, reasoning_effort: 'none', max_completion_tokens: 48 });
const answer = chat.choices[0].message.content.trim();
assert.equal(answer, '42');
assert.equal(chat.choices[0].finish_reason, 'stop');
assert.deepEqual(requests.map(r => r.status),
  cfg.phase === 'primary' ? [200, 200, 200, 200] : [200, 200, 404, 200, 200]);
assert.equal(new Set(requests.map(r => r.id)).size, requests.length);
console.log(JSON.stringify({ phase: cfg.phase, version, file: created, content_sha256: contentHash,
  answer, peerStatus, requests }));

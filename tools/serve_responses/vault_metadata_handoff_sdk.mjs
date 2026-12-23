// Check the same durable vault across two ordered native capacity profiles.
import assert from 'node:assert/strict';
import {createHash, randomBytes} from 'node:crypto';
import {readFileSync} from 'node:fs';
import {loadSdk} from '../serve_protocol/sdk.mjs';

const plan = JSON.parse(readFileSync(0, 'utf8'));
const base = new URL(plan.base);
assert.equal(base.protocol, 'https:');
assert.equal(base.hostname, '127.0.0.1');
assert.equal(base.pathname, '/v1');
assert.ok(['primary', 'light'].includes(plan.role));
const restoring = plan.role === 'light';
assert.equal(Boolean(plan.previous), restoring);
const {OpenAI, version} = loadSdk(plan.sdk);
const rows = [];

function client(key, tenant) {
  return new OpenAI({apiKey: key, baseURL: base.href, timeout: 55000, maxRetries: 0,
    fetch: async (url, options) => {
      if (url === 'data:,') return fetch(url, options);
      const req = new Request(url, options);
      const target = new URL(req.url);
      assert.equal(target.origin, base.origin);
      const res = await fetch(req);
      const trace = res.headers.get('x-request-id');
      assert.ok(trace && trace.startsWith('req-'));
      rows.push({method: req.method, path: target.pathname, status: res.status,
        tenant, trace, sent_bytes: typeof options?.body === 'string' ? Buffer.byteLength(options.body) : 0});
      return res;
    }});
}

const marker = restoring ? plan.previous.marker : randomBytes(16).toString('hex');
assert.match(marker, /^[a-f0-9]{32}$/);
const data = {q4t_marker: marker, ['界'.repeat(256)]: 'long key',
  value: '🌍'.repeat(8192)};
for (let i = Object.keys(data).length; i < 1024; i++) data['k-' + i] = String(i);
function digest(fields) {
  const hash = createHash('sha256');
  for (const key of Object.keys(fields).sort()) {
    hash.update(JSON.stringify([key, fields[key]])).update('\n');
  }
  return hash.digest('hex');
}
const metadataSha256 = digest(data);
const owner = client(plan.key, 'owner');
const vaults = owner.beta.agents.vaults;
const peer = client(plan.other, 'peer').beta.agents.vaults;
const filters = value => ({metadata: {q4t_marker: value}, limit: 2, status: 'active'});
let id = plan.previous?.id;
function full(vault) {
  assert.equal(vault.object, 'vault');
  assert.equal(vault.id, id);
  assert.equal(Object.keys(vault.metadata).length, 1024);
  assert.equal(digest(vault.metadata), metadataSha256);
}
async function listed() {
  const matches = (await vaults.list(filters(marker))).data;
  assert.equal(matches.length, 1);
  full(matches[0]);
}
const errorStatus = status => err => err instanceof OpenAI.APIError && err.status === status;
if (restoring) {
  assert.match(id, /^vault_[A-Za-z0-9_-]+$/);
  assert.equal(plan.previous.metadata_sha256, metadataSha256);
  const restored = await vaults.retrieve(id);
  full(restored);
  assert.equal(restored.name, 'Original capacity vault');
  await assert.rejects(peer.retrieve(id), errorStatus(404));
  const oversizedUpdate = Object.fromEntries(Array.from({length: 17}, (_, i) => ['bad-' + i, 'v']));
  await assert.rejects(vaults.update(id, {metadata: oversizedUpdate}), errorStatus(400));
  full(await vaults.retrieve(id));
  await listed();
  const small = {q4t_marker: marker + '-small'};
  assert.deepEqual((await vaults.update(id, {metadata: small})).metadata, small);
  assert.equal((await vaults.list(filters(marker))).data.length, 0);
  const remaining = (await vaults.list(filters(small.q4t_marker))).data;
  assert.equal(remaining.length, 1);
  assert.equal(remaining[0].id, id);
  assert.deepEqual(remaining[0].metadata, small);
  assert.equal((await vaults.delete(id)).deleted, true);
  assert.equal((await vaults.list(filters(small.q4t_marker))).data.length, 0);
} else {
  const created = await vaults.create({name: 'Before rename', metadata: data});
  id = created.id;
  assert.match(id, /^vault_[A-Za-z0-9_-]+$/);
  full(created);
  full(await vaults.retrieve(id));
  const renamed = await vaults.update(id, {name: 'Original capacity vault'});
  full(renamed);
  assert.equal(renamed.name, 'Original capacity vault');
  await assert.rejects(peer.retrieve(id), errorStatus(404));
  await listed();
}
const response = await owner.chat.completions.create({model: 'qwen3.8-flash-next',
  temperature: 0, max_tokens: 40, chat_template_kwargs: {enable_thinking: false},
  messages: [{role: 'user', content: 'Reply with only the number 42.'}]});
const answer = response.choices[0].message.content.trim();
assert.equal(answer, '42');
assert.equal(rows.length, restoring ? 11 : 6);
assert.equal(new Set(rows.map(r => r.trace)).size, rows.length);
process.stdout.write(JSON.stringify({role: plan.role, sdk: version, id, marker,
  metadata_sha256: metadataSha256, fields: 1024, answer, requests: rows}) + '\n');

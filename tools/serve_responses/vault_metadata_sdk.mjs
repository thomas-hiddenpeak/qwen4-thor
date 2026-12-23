// Exercise official vault resources on a loopback TLS service. Only sizes,
// request IDs and content digests leave the private process.
import assert from 'node:assert/strict';
import {createHash} from 'node:crypto';
import {readFileSync} from 'node:fs';
import {loadSdk} from '../serve_protocol/sdk.mjs';

const plan = JSON.parse(readFileSync(0, 'utf8'));
const base = new URL(plan.base);
assert.equal(base.protocol, 'https:');
assert.equal(base.hostname, '127.0.0.1');
const {OpenAI, version} = loadSdk(plan.sdk);
const requests = [];
function client(key, tenant) {
  return new OpenAI({apiKey: key, baseURL: base.href, timeout: 60000, maxRetries: 0,
    fetch: async (url, options) => {
      if (url === 'data:,') return fetch(url, options);
      const req = new Request(url, options);
      const target = new URL(req.url);
      assert.equal(target.origin, base.origin);
      const res = await fetch(req);
      requests.push({method: req.method, path: target.pathname, tenant,
        status: res.status, trace: res.headers.get('x-request-id'),
        sentBytes: typeof options?.body === 'string' ? Buffer.byteLength(options.body) : null,
        responseLength: res.headers.get('content-length')});
      return res;
    }});
}
const metadata = {team: 'release', ['界'.repeat(256)]: 'wide key'};
for (let i = 0; i < 5; ++i) metadata['value-' + i] = String.fromCodePoint(0x1f30d + i).repeat(1048576);
for (let i = Object.keys(metadata).length; i < 1024; ++i) metadata['k-' + i] = String(i);
function hashMap(fields) {
  const hash = createHash('sha256');
  for (const key of Object.keys(fields).sort()) hash.update(JSON.stringify([key, fields[key]])).update('\n');
  return hash.digest('hex');
}
const digest = hashMap(metadata);
const narrow = Object.fromEntries(Array.from({length: 17}, (_, i) => ['k' + i, 'v']));
const owner = client(plan.key, 'owner');
const vaults = owner.beta.agents.vaults;
const other = client(plan.other, 'peer').beta.agents.vaults;
let id;
const full = obj => {
  assert.equal(obj.object, 'vault');
  assert.equal(obj.id, id);
  assert.equal(Object.keys(obj.metadata).length, 1024);
  assert.equal(hashMap(obj.metadata), digest);
};
const errorWith = (status, code) => err => err instanceof OpenAI.APIError &&
  err.status === status && (!code || err.error?.code === code || err.code === code);
try {
  const created = await vaults.create({name: 'Full metadata', metadata});
  id = created.id;
  assert.ok(id.startsWith('vault_'));
  full(created);
  full(await vaults.retrieve(id));
  const renamed = await vaults.update(id, {name: 'Renamed'});
  assert.equal(renamed.name, 'Renamed');
  full(renamed);
  await assert.rejects(vaults.update(id, {metadata: narrow}), errorWith(400));
  full(await vaults.retrieve(id));
  await assert.rejects(other.retrieve(id), errorWith(404));
  const match = {metadata: {team: 'release'}, status: 'active', limit: 2};
  assert.equal((await other.list(match)).data.length, 0);
  const records = (await vaults.list(match)).data;
  assert.equal(records.length, 1);
  full(records[0]);
  assert.equal((await vaults.list({...match, metadata: {team: 'missing'}})).data.length, 0);
  await assert.rejects(vaults.list({metadata: narrow}), errorWith(400));
  const overCount = Object.fromEntries(Array.from({length: 1025}, (_, i) => ['x'+i, 'v']));
  await assert.rejects(vaults.create({metadata: overCount}), errorWith(400));
  const limited = {'one': 'a'.repeat(600000), 'two': 'b'.repeat(600000)};
  await assert.rejects(other.create({metadata: limited}), errorWith(413, 'client_body_limit_exceeded'));
  const replaced = await vaults.update(id, {metadata: {team: 'small'}});
  assert.deepEqual(replaced.metadata, {team: 'small'});
  assert.equal((await vaults.list(match)).data.length, 0);
  assert.equal((await vaults.delete(id)).deleted, true);
  assert.equal((await vaults.list({...match, metadata: {team: 'small'}})).data.length, 0);
  const response = await owner.chat.completions.create({model: 'qwen3.8-flash-next',
    temperature: 0, max_tokens: 40, chat_template_kwargs: {enable_thinking: false},
    messages: [{role: 'user', content: 'Reply with only the number 42.'}]});
  const answer = response.choices[0].message.content.trim();
  assert.equal(answer, '42');
  assert.ok(requests[0].sentBytes >= 20 * 1024 ** 2);
  assert.ok(requests[11].sentBytes > 1024 ** 2);
  assert.ok(requests.every(r => r.trace));
  assert.equal(new Set(requests.map(r => r.trace)).size, requests.length);
  assert.equal(requests.length, 17);
  console.log(JSON.stringify({sdk:version,id,answer,metadata_sha256:digest,
    request_bytes:requests[0].sentBytes,field_count:1024,requests}));
} catch (err) {
  console.error(JSON.stringify({id, requests, error:err.name, status:err.status,
    code:err.code, message:String(err.message).slice(0,1024)}));
  process.exitCode=1;
}

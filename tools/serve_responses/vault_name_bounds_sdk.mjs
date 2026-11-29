// Exercise the request limit, normalized stored names and separate metadata
// rules through the installed SDK. Large inputs are recorded by digest.
import assert from 'node:assert/strict';
import {createHash, randomBytes} from 'node:crypto';
import {closeSync, openSync, readFileSync, writeSync} from 'node:fs';
import {loadSdk} from '../serve_protocol/sdk.mjs';

const plan = JSON.parse(readFileSync(0, 'utf8'));
const base = new URL(plan.base);
assert.equal(base.protocol, 'https:');
assert.equal(base.hostname, '127.0.0.1');
const {OpenAI, version} = loadSdk(plan.sdk);
const requests = [];
const traces = new Set();
const secret = randomBytes(32).toString('hex');
const output = plan.observations ? openSync(plan.observations, 'wx', 0o600) : null;
const limit = 1048576;

function countCharacters(text) {
  let count = 0;
  for (const _ of text) ++count;
  return count;
}
function padded(label) {
  assert.equal(countCharacters(label), 1);
  return ' '.repeat(limit - 2) + '\u3000' + label;
}
function client(key, tenant) {
  return new OpenAI({apiKey: key, baseURL: base.href, maxRetries: 0, timeout: 35000,
    fetch: async (url, options) => {
      if (url === 'data:,') return fetch(url, options);
      assert.ok(requests.length < 24);
      const request = new Request(url, options);
      const target = new URL(request.url);
      assert.equal(target.origin, base.origin);
      const wire = request.body ? await request.clone().text() : '';
      const body = wire ? JSON.parse(wire) : null;
      const res = await fetch(request);
      const mime = res.headers.get('content-type')?.split(';')[0];
      assert.equal(mime, 'application/json');
      const reply = await res.clone().json();
      assert.ok(!JSON.stringify(reply).includes(secret), 'Write-only credential appeared in a reply');
      const row = {method: request.method, path: target.pathname, query: target.search.slice(1),
        status: res.status, mime, tenant, trace: res.headers.get('x-request-id'),
        sent_bytes: Buffer.byteLength(wire), reply};
      if (typeof body?.name === 'string') {
        row.name = {characters: countCharacters(body.name), bytes: Buffer.byteLength(body.name),
          sha256: createHash('sha256').update(body.name).digest('hex')};
      } else if (body && 'name' in body) {
        row.name = body.name;
      }
      if (body?.metadata) row.metadata_entries = Object.keys(body.metadata).length;
      assert.ok(row.trace && !traces.has(row.trace));
      traces.add(row.trace);
      requests.push(row);
      if (output !== null) writeSync(output, JSON.stringify(row) + '\n');
      return res;
    }});
}
const owner = client(plan.key, 'owner');
const vaults = owner.beta.agents.vaults;
const peer = client(plan.other, 'peer').beta.agents.vaults;
const error = (status, field) => e => e instanceof OpenAI.APIError && e.status === status &&
  (status === 404 ? e.error?.code === 'object_not_found' :
    e.error?.code === 'invalid_request' && e.error?.param === field);

const metadata = {project: 'q4t-name-limits'};
const initial = padded('界');
let vaultId;
function checkVault(row, name) {
  assert.equal(row.id, vaultId);
  assert.equal(row.object, 'vault');
  assert.equal(row.name, name);
  assert.deepEqual(row.metadata, metadata);
}
try {
  const created = await vaults.create({name: initial, metadata});
  vaultId = created.id;
  assert.ok(vaultId.startsWith('vault_'));
  checkVault(created, '界');
  checkVault(await vaults.retrieve(vaultId), '界');
  await assert.rejects(vaults.create({name: initial + ' ', metadata}), error(400, 'name'));
  const page = await vaults.list({status: 'active', metadata, limit: 2});
  assert.deepEqual(page.data.map(r => r.id), [vaultId]);

  const renamed = padded('修');
  checkVault(await vaults.update(vaultId, {name: renamed}), '修');
  await assert.rejects(vaults.update(vaultId, {name: renamed + ' '}), error(400, 'name'));
  checkVault(await vaults.retrieve(vaultId), '修');
  const wide = '界'.repeat(85) + '.';
  assert.equal(Buffer.byteLength(wide), 256);
  checkVault(await vaults.update(vaultId, {name: wide}), wide);
  await assert.rejects(vaults.update(vaultId, {name: wide + '.'}), error(400, 'name'));
  checkVault(await vaults.update(vaultId, {}), wide);
  checkVault(await vaults.update(vaultId, {name: null}), null);
  checkVault(await vaults.retrieve(vaultId), null);
  await assert.rejects(peer.retrieve(vaultId), error(404));

  const credentials = vaults.credentials;
  const scope = {vault_id: vaultId};
  const name = padded('钥');
  const auth = {type: 'static_bearer', token: secret, mcp_server_url: 'https://records.example.test/mcp'};
  const credential = await credentials.create(vaultId, {name, auth, metadata});
  assert.equal(credential.object, 'vault.credential');
  assert.ok(credential.id.startsWith('cred_'));
  assert.equal(credential.vault_id, vaultId);
  assert.equal(credential.name, '钥');
  assert.deepEqual(credential.metadata, metadata);
  assert.deepEqual(credential.auth, {type: auth.type, mcp_server_url: auth.mcp_server_url});
  await assert.rejects(credentials.create(vaultId, {name: name + ' ', auth}), error(400, 'name'));
  const excess = Object.fromEntries(Array.from({length: 17}, (_, i) => ['k'+i, 'v']));
  await assert.rejects(credentials.create(vaultId, {name: 'extra', auth, metadata: excess}), error(400, 'metadata'));
  assert.deepEqual((await credentials.list(vaultId, {status:'active', limit: 2})).data, [credential]);
  assert.deepEqual(await credentials.retrieve(credential.id, scope), credential);
  await assert.rejects(peer.credentials.retrieve(credential.id, scope), error(404));
  assert.equal((await credentials.delete(credential.id, scope)).deleted, true);
  assert.deepEqual((await credentials.list(vaultId, {status: 'archived'})).data.map(r => r.id), [credential.id]);
  assert.equal((await vaults.delete(vaultId)).deleted, true);
  assert.deepEqual((await vaults.list({status: 'active', metadata, limit: 2})).data, []);

  const chat = await owner.chat.completions.create({model: 'qwen3.8-flash-next', temperature: 0, max_tokens: 40,
    chat_template_kwargs: {enable_thinking:false}, messages: [{role:'user',content:'Reply with only the number 42.'}]});
  assert.equal(chat.choices[0].finish_reason, 'stop');
  assert.equal(chat.choices[0].message.content.trim(), '42');
  assert.deepEqual(requests.map(r => r.status),
    [201,200,400,200,200,400,200,200,400,200,200,200,404,201,400,400,200,200,404,200,200,200,200,200]);
  for (const i of [0,4,13]) assert.equal(requests[i].name.characters, limit);
  for (const i of [2,5,14]) assert.equal(requests[i].name.characters, limit+1);
  assert.equal(requests[7].name.bytes, 256);
  assert.equal(requests[8].name.bytes, 257);
  assert.equal(requests[15].metadata_entries, 17);
  process.stdout.write(JSON.stringify({sdk: version, id: vaultId, credential: credential.id,
    raw_name_characters: limit, trimmed_name_bytes: 256, answer: '42', requests}) + '\n');
} finally {
  if (output !== null) closeSync(output);
}

// Check the normalized names and a write-only credential across two ordered native capacity profiles.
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
const secret = randomBytes(32).toString('hex');

function client(key, tenant) {
  return new OpenAI({apiKey: key, baseURL: base.href, timeout: 55000, maxRetries: 0,
    fetch: async (url, options) => {
      if (url === 'data:,') return fetch(url, options);
      const req = new Request(url, options);
      const target = new URL(req.url);
      assert.equal(target.origin, base.origin);
      const res = await fetch(req);
      const reply = await res.clone().json();
      assert.ok(!JSON.stringify(reply).includes(secret));
      const trace = res.headers.get('x-request-id');
      assert.ok(trace && trace.startsWith('req-'));
      rows.push({method: req.method, path: target.pathname, status: res.status,
        tenant, trace, sent_bytes: typeof options?.body === 'string' ? Buffer.byteLength(options.body) : 0});
      return res;
    }});
}

const owner = client(plan.key, 'owner');
const vaults = owner.beta.agents.vaults;
const foreign = client(plan.other, 'peer').beta.agents.vaults;
const marker = plan.previous?.marker ?? randomBytes(16).toString('hex');
assert.match(marker, /^[a-f0-9]{32}$/);
const fields = {q4t_marker: marker};
const vaultName = '界'.repeat(85) + '.';
const credentialName = '钥'.repeat(85) + '.';
assert.equal(Buffer.byteLength(vaultName), 256);
assert.equal(Buffer.byteLength(credentialName), 256);
let vaultId = plan.previous?.vault;
let credentialId = plan.previous?.credential;
const scope = () => ({vault_id: vaultId});
const auth = {type: 'static_bearer', mcp_server_url: 'https://records.example.test/mcp'};
const inputAuth = {...auth, token: secret};

function verifyVault(row, name) {
  assert.equal(row.id, vaultId);
  assert.equal(row.object, 'vault');
  assert.equal(row.name, name);
  assert.deepEqual(row.metadata, fields);
}
function verifyCredential(row) {
  assert.equal(row.id, credentialId);
  assert.equal(row.object, 'vault.credential');
  assert.equal(row.vault_id, vaultId);
  assert.equal(row.name, credentialName);
  assert.deepEqual(row.auth, auth);
  assert.deepEqual(row.metadata, fields);
}
const rejects = (status, param) => e => e instanceof OpenAI.APIError && e.status === status &&
  (status === 404 ? e.error?.code === 'object_not_found' :
    e.error?.code === 'invalid_request' && e.error?.param === param);

if (restoring) {
  assert.match(vaultId, /^vault_[A-Za-z0-9_-]+$/);
  assert.match(credentialId, /^cred_[A-Za-z0-9_-]+$/);
  verifyVault(await vaults.retrieve(vaultId), vaultName);
  verifyCredential(await vaults.credentials.retrieve(credentialId, scope()));
  await assert.rejects(foreign.credentials.retrieve(credentialId, scope()), rejects(404));
  const excess = Object.fromEntries(Array.from({length: 17}, (_, i) => ['key' + i, 'v']));
  await assert.rejects(vaults.credentials.create(vaultId, {name:'extra',auth:inputAuth,metadata:excess}),
                       rejects(400, 'metadata'));
  verifyVault(await vaults.update(vaultId, {name: null}), null);
  verifyVault(await vaults.update(vaultId, {}), null);
  assert.equal((await vaults.credentials.delete(credentialId, scope())).deleted, true);
  assert.equal((await vaults.delete(vaultId)).deleted, true);
  assert.deepEqual((await vaults.list({status:'active', metadata:fields, limit:2})).data, []);
} else {
  const created = await vaults.create({name: '　' + vaultName + '　', metadata: fields});
  vaultId = created.id;
  assert.match(vaultId, /^vault_[A-Za-z0-9_-]+$/);
  verifyVault(created, vaultName);
  const credential = await vaults.credentials.create(vaultId, {name:'　'+credentialName+'　',metadata:fields,auth:inputAuth});
  credentialId = credential.id;
  assert.match(credentialId, /^cred_[A-Za-z0-9_-]+$/);
  verifyCredential(credential);
  verifyCredential(await vaults.credentials.retrieve(credentialId, scope()));
  await assert.rejects(vaults.update(vaultId, {name:vaultName + '.'}), rejects(400, 'name'));
  await assert.rejects(foreign.retrieve(vaultId), rejects(404));
}
const chat = await owner.chat.completions.create({model:'qwen3.8-flash-next',temperature:0,max_tokens:40,
  chat_template_kwargs:{enable_thinking:false},messages:[{role:'user',content:'Reply with only the number 42.'}]});
const answer = chat.choices[0].message.content.trim();
assert.equal(chat.choices[0].finish_reason, 'stop');
assert.equal(answer, '42');
assert.deepEqual(rows.map(r => r.status), restoring ? [200,200,404,400,200,200,200,200,200,200] :
  [201,201,200,400,404,200]);
assert.equal(new Set(rows.map(r => r.trace)).size,rows.length);
process.stdout.write(JSON.stringify({role:plan.role,sdk:version,vault:vaultId,credential:credentialId,marker,
  vault_name_sha256:createHash('sha256').update(vaultName).digest('hex'),
  credential_name_sha256:createHash('sha256').update(credentialName).digest('hex'),
  answer,requests:rows}) + '\n');

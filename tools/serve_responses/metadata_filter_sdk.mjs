// Exercise complete Unicode metadata through a private two-client TLS service.
import assert from 'node:assert/strict';
import {createHash, randomBytes} from 'node:crypto';
import {readFileSync} from 'node:fs';
import {loadSdk} from '../serve_protocol/sdk.mjs';

const plan = JSON.parse(readFileSync(0, 'utf8'));
const base = new URL(plan.base);
assert.equal(base.protocol, 'https:');
assert.equal(base.hostname, '127.0.0.1');
assert.equal(base.pathname, '/v1');
const {OpenAI, version} = loadSdk(plan.sdk);
const requests = [];
function client(key, tenant) {
  return new OpenAI({apiKey: key, baseURL: base.href, timeout: 55000, maxRetries: 0,
    fetch: async (url, options) => {
      if (url === 'data:,') return fetch(url, options);
      const request = new Request(url, options);
      const target = new URL(request.url);
      assert.equal(target.origin, base.origin);
      const response = await fetch(request);
      const fields = [...target.searchParams].filter(([k]) => k.startsWith('metadata['));
      const row = {tenant, method: request.method, path: target.pathname, status: response.status,
        trace: response.headers.get('x-request-id'), filter_count: fields.length,
        target_bytes: Buffer.byteLength(target.pathname + target.search),
        target_sha256: createHash('sha256').update(target.pathname + target.search).digest('hex')};
      requests.push(row);
      if (fields.length === 16) {
        assert.ok(row.target_bytes > 110000);
        assert.ok(fields.every(([k, v]) => [...k.slice(9, -1)].length === 64 && [...v].length === 512));
      }
      return response;
    }});
}

const owner = client(plan.key, 'owner');
const peer = client(plan.other, 'peer');
const ids = {...plan.ids};
const metadata = {};
for (let i = 0; i < 16; i++) {
  const key = String.fromCodePoint(0x20000 + i).repeat(64);
  metadata[key] = String.fromCodePoint(0x20020 + i).repeat(511) + '\n';
}
const different = {...metadata};
const first = Object.keys(different)[0];
different[first] = different[first].slice(0, -1) + '\t';
const model = 'qwen3.8-flash-next';
const ask = 'Reply with only the number 42.';
const completion = {model, temperature: 0, max_tokens: 40,
  chat_template_kwargs: {enable_thinking: false}, messages: [{role: 'user', content: ask}]};
const status = expected => error => error instanceof OpenAI.APIError && error.status === expected;
assert.ok(['prepare', 'restore', 'all'].includes(plan.action));
async function createRecords() {
  const chat = await owner.chat.completions.create({...completion, store: true, metadata});
  assert.equal(chat.choices[0].message.content.trim(), '42');
  ids.chat = chat.id;
  const vaults = owner.beta.agents.vaults;
  ids.vault = (await vaults.create({name: 'Project records', metadata})).id;
  const secret = randomBytes(32).toString('hex');
  const credential = await vaults.credentials.create(ids.vault, {name: 'Project reader', metadata,
    auth: {type: 'static_bearer', token: secret, mcp_server_url: 'https://records.example.test/mcp'}});
  assert.ok(!JSON.stringify(credential).includes(secret));
  ids.credential = credential.id;
  ids.session = (await owner.beta.agents.sessions.create({environment: {type: 'none'},
    agent: {model, reasoning: {effort: 'none'}}, metadata, input: ask})).id;
}
function collections(c) {
  const vaults = c.beta.agents.vaults;
  return {
    session: filter => c.beta.agents.sessions.list({metadata: filter, limit: 2}),
    vault: filter => vaults.list({metadata: filter, status: 'active', limit: 2}),
    credential: filter => vaults.credentials.list(ids.vault, {metadata: filter, status: 'active', limit: 2}),
    chat: filter => c.chat.completions.list({metadata: filter, limit: 2}),
  };
}
async function checkRecords() {
  assert.deepEqual(Object.keys(ids).sort(), ['chat', 'credential', 'session', 'vault']);
  const others = collections(peer);
  for (const [name, list] of Object.entries(collections(owner))) {
    const found = (await list(metadata)).data;
    assert.deepEqual(found.map(item => item.id), [ids[name]], name);
    assert.deepEqual(found[0].metadata, metadata);
    assert.deepEqual((await list(different)).data, []);
    if (name === 'credential') {
      await assert.rejects(others[name](metadata), status(404));
    } else {
      assert.deepEqual((await others[name](metadata)).data, []);
    }
  }
  await assert.rejects(owner.beta.agents.sessions.list({metadata: {'': 'x'}}), status(400));
  const sessions = owner.beta.agents.sessions;
  let state = await sessions.retrieve(ids.session);
  for (let i = 0; i < 6 && state.status === 'in_progress'; i++) {
    await new Promise(resolve => setTimeout(resolve, 1800));
    state = await sessions.retrieve(ids.session);
  }
  assert.equal(state.status, 'idle');
  const items = (await sessions.items.list(ids.session, {order: 'asc'})).data;
  const reply = items.filter(i => i.role === 'assistant').flatMap(i => i.content).map(p => p.text).join('');
  assert.match(reply, /\b42\b/);
}
async function cleanRecords() {
  const vaults = owner.beta.agents.vaults;
  await vaults.credentials.delete(ids.credential, {vault_id: ids.vault});
  await vaults.delete(ids.vault);
  assert.equal((await owner.beta.agents.sessions.delete(ids.session)).deleted, true);
  assert.equal((await owner.chat.completions.delete(ids.chat)).deleted, true);
  for (const list of Object.values(collections(owner))) assert.deepEqual((await list(metadata)).data, []);
}

try {
  if (plan.action !== 'restore') await createRecords();
  await checkRecords();
  if (plan.action !== 'prepare') await cleanRecords();
  const answer = (await owner.chat.completions.create(completion)).choices[0].message.content.trim();
  assert.equal(answer, '42');
  assert.ok(requests.every(r => r.trace));
  assert.equal(new Set(requests.map(r => r.trace)).size, requests.length);
  console.log(JSON.stringify({sdk: version, ids, answer, records: 4, action: plan.action, requests}));
} catch (error) {
  console.error(JSON.stringify({ids, requests}));
  throw error;
}

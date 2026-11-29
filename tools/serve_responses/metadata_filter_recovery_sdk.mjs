// Preserve the client's original collection URLs and resource IDs across a managed fault.
import assert from 'node:assert/strict';
import {createHash, randomBytes, randomInt} from 'node:crypto';
import {readFileSync} from 'node:fs';
import {setTimeout as delay} from 'node:timers/promises';
import {loadSdk} from '../serve_protocol/sdk.mjs';

const plan = JSON.parse(readFileSync(0, 'utf8'));
const base = new URL(plan.base);
assert.equal(base.protocol, 'http:');
assert.equal(base.hostname, '127.0.0.1');
assert.ok(base.port && base.pathname === '/v1' && !base.username && !base.password);
const {OpenAI, version} = loadSdk(plan.sdk);
const prepare = plan.phase === 'prepare';
assert.ok(prepare || plan.phase === 'restore');
assert.equal(prepare, !plan.prior);
const rows = [];
const digest = value => createHash('sha256').update(value).digest('hex');
let nextRequest = 0;
function client(key, tenant) {
  return new OpenAI({apiKey: key, baseURL: base.href, timeout: 55000, maxRetries: 0,
    fetch: async (input, options) => {
      if (input === 'data:,') return fetch(input, options);
      const request = new Request(input, options);
      const target = new URL(request.url);
      assert.equal(target.origin, base.origin);
      assert.ok(rows.length < (prepare ? 8 : 20));
      // The registered gateway allocates five requests per client per second.
      await delay(Math.max(0, nextRequest - Date.now()));
      nextRequest = Date.now() + 250;
      const response = await fetch(request);
      const name = target.pathname + target.search;
      const fields = [...target.searchParams].filter(([k]) => k.startsWith('metadata['));
      if (request.method === 'GET') {
        assert.equal(fields.length, 16);
        assert.ok(Buffer.byteLength(name) > 110000);
        assert.ok(fields.every(([k, v]) => [...k.slice(9, -1)].length === 64 && [...v].length === 512));
      }
      rows.push({tenant, method: request.method, path: target.pathname, status: response.status,
        trace: response.headers.get('x-request-id'), bytes: Buffer.byteLength(name), target_sha256: digest(name)});
      return response;
    }});
}
const owner = client(plan.key, 'owner');
const peer = client(plan.other, 'peer');
const seed = prepare ? randomInt(0x20000, 0x2a6df) : plan.prior.seed;
assert.ok(Number.isInteger(seed) && seed >= 0x20000 && seed < 0x2a6df);
const marker = String.fromCodePoint(seed);
const ids = prepare ? {} : {...plan.prior.ids};
const metadata = Object.fromEntries(Array.from({length: 16}, (_, i) => [
  String.fromCodePoint(0x20000 + i).repeat(63) + marker,
  String.fromCodePoint(0x20100 + i).repeat(510) + marker + '\n']));
const mismatch = {...metadata};
const first = Object.keys(metadata)[0];
mismatch[first] = metadata[first].slice(0, -1) + '\t';
const model = 'qwen3.8-flash-next';
async function write() {
  const chat = await owner.chat.completions.create({store: true, metadata, model, temperature: 0,
    max_tokens: 40, chat_template_kwargs: {enable_thinking: false},
    messages: [{role: 'user', content: 'Reply with only the number 42.'}]});
  assert.equal(chat.choices[0].message.content.trim(), '42');
  ids.chat = chat.id;
  const vaults = owner.beta.agents.vaults;
  ids.vault = (await vaults.create({name: 'Release records', metadata})).id;
  const secret = randomBytes(32).toString('hex');
  const cred = await vaults.credentials.create(ids.vault, {name: 'Records reader', metadata,
    auth: {type: 'static_bearer', token: secret, mcp_server_url: 'https://records.example.test/mcp'}});
  assert.ok(!JSON.stringify(cred).includes(secret));
  ids.credential = cred.id;
  const session = await owner.beta.agents.sessions.create({environment: {type: 'openai_hosted', files: []},
    agent: {model, reasoning: {effort: 'none'}}, metadata});
  assert.equal(session.status, 'idle');
  ids.session = session.id;
}
function collections(c) {
  const vaults = c.beta.agents.vaults;
  return {session: m => c.beta.agents.sessions.list({metadata: m, limit: 1}),
    vault: m => vaults.list({metadata: m, limit: 1, status: 'active'}),
    credential: m => vaults.credentials.list(ids.vault, {metadata: m, limit: 1, status: 'active'}),
    chat: m => c.chat.completions.list({metadata: m, limit: 1})};
}
try {
  if (prepare) await write();
  const matches = {};
  const mine = collections(owner);
  const other = collections(peer);
  for (const [name, list] of Object.entries(mine)) {
    const {data} = await list(metadata);
    assert.deepEqual(data.map(item => item.id), [ids[name]]);
    assert.deepEqual(data[0].metadata, metadata);
    if (name === 'chat') assert.equal(data[0].choices[0].message.content.trim(), '42');
    if (name === 'session') assert.equal(data[0].status, 'idle');
    matches[name] = {id: data[0].id, target_sha256: rows.at(-1).target_sha256,
      metadata_sha256: digest(JSON.stringify(Object.entries(data[0].metadata).sort()))};
    if (!prepare) {
      assert.deepEqual(matches[name], plan.prior.matches[name]);
      assert.deepEqual((await list(mismatch)).data, []);
      if (name === 'credential') {
        await assert.rejects(other[name](metadata), e => e instanceof OpenAI.APIError && e.status === 404);
      } else {
        assert.deepEqual((await other[name](metadata)).data, []);
      }
    }
  }
  if (!prepare) {
    const vaults = owner.beta.agents.vaults;
    await vaults.credentials.delete(ids.credential, {vault_id: ids.vault});
    await vaults.delete(ids.vault);
    assert.equal((await owner.beta.agents.sessions.delete(ids.session)).deleted, true);
    assert.equal((await owner.chat.completions.delete(ids.chat)).deleted, true);
    for (const list of Object.values(mine)) assert.deepEqual((await list(metadata)).data, []);
  }
  assert.equal(rows.length, prepare ? 8 : 20);
  assert.ok(rows.every(r => r.trace));
  assert.equal(new Set(rows.map(r => r.trace)).size, rows.length);
  console.log(JSON.stringify({sdk: version, phase: plan.phase, seed, ids, matches, saved_answer: '42', rows}));
} catch (err) {
  console.error(JSON.stringify({phase: plan.phase, seed, ids, rows, error: err.message}));
  process.exitCode = 1;
}

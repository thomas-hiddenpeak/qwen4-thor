import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { pathToFileURL } from 'node:url';
import { join } from 'node:path';

const cfg = JSON.parse(readFileSync(0, 'utf8'));
const target = new URL(cfg.base);
assert.equal(target.protocol, 'https:');
assert.equal(target.hostname, '127.0.0.1');
assert.equal(target.pathname, '/v1');
assert.equal(cfg.step, 'client');
const { default: OpenAI } = await import(pathToFileURL(join(cfg.sdkDir, 'index.mjs')));
const sdk = JSON.parse(readFileSync(join(cfg.sdkDir, 'package.json'), 'utf8')).version;
assert.equal(sdk, cfg.version);
const rows = [];
const api = new OpenAI({
  apiKey: cfg.alpha, baseURL: cfg.base, maxRetries: 0, timeout: 25000,
  fetch: async (url, options) => {
    const req = new Request(url, options);
    const path = new URL(req.url);
    assert.equal(path.origin, target.origin);
    assert.ok(rows.length < 5);
    const body = await req.clone().text();
    const res = await fetch(req, {redirect: 'error'});
    rows.push({method: req.method, path: path.pathname, query: [...path.searchParams],
      body: body ? JSON.parse(body) : null, owner: 'alpha', status: res.status,
      trace: res.headers.get('x-request-id'), response: await res.clone().json()});
    return res;
  },
}).vectorStores;

function policy(store, days) {
  if (days === null) {
    assert.equal(Object.hasOwn(store, 'expires_after'), false);
    assert.equal(store.expires_at, null);
  } else {
    assert.deepEqual(store.expires_after, {anchor: 'last_active_at', days});
    assert.equal(store.expires_at, store.last_active_at + days * 86400);
  }
  return store;
}

const [first, second] = cfg.ids;
assert.deepEqual(policy(await api.retrieve(first), null), rows.at(-1).response);
assert.deepEqual(policy(await api.update(first, {
  expires_after: {anchor: 'last_active_at', days: cfg.days},
}), cfg.days), rows.at(-1).response);
const page = await api.list({limit: 10});
assert.deepEqual(page.data.map(v => v.id).sort(), [first, second].sort());
assert.deepEqual(page.data.map(s => policy(s, s.id === first ? cfg.days : 3)), rows.at(-1).response.data);
assert.deepEqual(policy(await api.update(first, {expires_after: null}), null), rows.at(-1).response);
await assert.rejects(api.create({expires_after: null}), e =>
  e instanceof OpenAI.APIError && e.status === 400 && e.param === 'expires_after');
assert.equal(rows.length, 5);
assert.equal(new Set(rows.map(r => r.trace)).size, 5);
process.stdout.write(JSON.stringify({step: cfg.step, ids: cfg.ids, sdk, rows}));

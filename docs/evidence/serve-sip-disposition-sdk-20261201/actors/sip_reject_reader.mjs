// Observe one installed official Node SDK rejecting a SIP call over verified TLS.
import assert from 'node:assert/strict';
import {createHash} from 'node:crypto';
import {readFileSync} from 'node:fs';
import {resolve} from 'node:path';
import {pathToFileURL} from 'node:url';

const plan = JSON.parse(readFileSync(0, 'utf8'));
const dir = resolve(process.argv[2]);
const version = JSON.parse(readFileSync(resolve(dir, 'package.json'))).version;
assert.equal(plan.sdk, 'node-' + version);
const {default: OpenAI} = await import(pathToFileURL(resolve(dir, 'index.mjs')).href);
const base = new URL(plan.base);
assert.equal(base.protocol, 'https:');
assert.equal(base.hostname, '127.0.0.1');
assert.equal(base.pathname, '/v1');
assert.ok(base.port && !(base.search || base.hash || base.username || base.password));
assert.ok(['live', 'realtime'].includes(plan.family));
const live = plan.family === 'live';
assert.ok((live ? /^live_[A-Za-z0-9_-]{8,128}$/ : /^rtc_[A-Za-z0-9_-]{8,128}$/).test(plan.id));
const route = (live ? '/live/sessions/' : '/realtime/calls/') + plan.id + '/reject';
const sha = bytes => createHash('sha256').update(bytes).digest('hex');
const rows = [];
for (const [role, expected] of [['peer', 404], ['owner', 200], ['owner', 404]]) {
  const client = new OpenAI({apiKey: plan[role], baseURL: plan.base, maxRetries: 0, timeout: 8000,
    fetch: async (url, init) => {
      const request = new Request(url, init);
      assert.equal(request.method, 'POST');
      assert.equal(request.url, plan.base + route);
      assert.equal(request.headers.get('authorization'), 'Bearer ' + plan[role]);
      const body = Buffer.from(await request.clone().arrayBuffer());
      assert.deepEqual(JSON.parse(body), {status_code: 486});
      const response = await fetch(request);
      const raw = Buffer.from(await response.clone().arrayBuffer());
      assert.ok(raw.length < 8192);
      const at = new URL(request.url);
      rows.push({role, method: request.method, path: at.pathname, query: at.search.slice(1),
        lang: request.headers.get('x-stainless-lang'), version: request.headers.get('x-stainless-package-version'),
        trace: response.headers.get('x-request-id'), status: response.status,
        error: raw.length ? JSON.parse(raw).error.code : null,
        bytes: raw.length, reply_sha256: sha(raw), request_sha256: sha(body), status_code: 486});
      return response;
    }});
  const calls = live ? client.live?.sessions : client.realtime.calls;
  const mode = calls ? 'resource' : 'generic';
  assert.equal(mode, plan.mode);
  const before = rows.length;
  try {
    const request = calls ? calls.reject(plan.id, {status_code: 486})
                          : client.post(route, {body: {status_code: 486}});
    const {response, data} = await request.withResponse();
    assert.equal(expected, 200);
    assert.equal(response.status, 200);
    assert.equal(data, undefined);
    assert.equal(response.headers.get('content-length'), '0');
    assert.equal(response.headers.get('content-type').split(';')[0], 'application/json');
  } catch (error) {
    if (!Number.isInteger(error.status)) throw error;
    assert.equal(expected, 404);
    assert.equal(error.status, 404);
  }
  assert.equal(rows.length, before + 1);
  assert.equal(rows.at(-1).status, expected);
}
process.stdout.write(JSON.stringify({sdk: plan.sdk, mode: plan.mode, family: plan.family, id: plan.id, rows}) + '\n');

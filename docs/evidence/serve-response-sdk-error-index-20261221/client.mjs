/** Use actual resource methods when present. Nothing leaves this process. */
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { pathToFileURL } from 'node:url';

const [root, pkg] = process.argv.slice(2);
const { default: OpenAI } = await import(pathToFileURL(resolve(pkg, 'index.mjs')));
const { version } = JSON.parse(readFileSync(resolve(pkg, 'package.json')));
const { singleWriteClient } = await import(pathToFileURL(resolve(root, 'tools/serve_responses/write_client.mjs')));
const rows = JSON.parse(readFileSync(0, 'utf8'));
const node = {};
for (const [key, row] of Object.entries(rows)) {
  const { rid, body, action } = row;
  const sent = [];
  const client = new OpenAI({ apiKey: 'fixture', baseURL: 'https://q4t.invalid/v1', maxRetries: 2,
    fetch: async (url, init) => {
      const u = new URL(url);
      assert.equal(u.origin, 'https://q4t.invalid');
      assert.equal(u.hash, '');
      assert.equal(sent.length, 0);
      assert.equal(u.pathname + u.search, row.path);
      assert.deepEqual(init.body ? JSON.parse(init.body) : null, body);
      sent.push([init.method, u.pathname + u.search, new Headers(init.headers).get('x-stainless-retry-count')]);
      return new Response(row.raw, { status: row.status, headers: {
        'content-type': 'application/json', 'x-request-id': 'fixture-request', 'x-should-retry': 'true',
      } });
    } });
  const once = row.method === 'GET' || key.endsWith('/invalid') ? client.withOptions({ maxRetries: 0, fetchOptions: { redirect: 'error' } })
    : singleWriteClient(client);
  const svc = row.beta ? once.beta.responses : once.responses;
  const resource = !!svc && (action !== 'compact' || !!svc.compact);
  try {
    if (resource) {
      await ({
        create: () => svc.create(body), compact: () => svc.compact(body),
        count: () => svc.inputTokens.count(body), get: () => svc.retrieve(rid),
        items: () => svc.inputItems.list(rid), cancel: () => svc.cancel(rid), delete: () => svc.delete(rid),
      })[action]();
    } else {
      await once[row.method.toLowerCase()](row.path.slice(3), body ? {body} : {});
    }
    assert.fail('Unexpected success ' + key);
  } catch (exc) {
    if (key.endsWith('/guard') && exc instanceof TypeError) {
      assert.equal(exc.message, row.beta ? 'Expected a relative SDK resource path' : 'Invalid response ID');
      assert.deepEqual(sent, []);
      node[key] = { access: resource ? 'resource' : 'generic', attempts: sent, exception: exc.constructor.name };
      continue;
    }
    assert.equal(exc.status, row.status, key + ' ' + exc);
    assert.deepEqual(exc.error, JSON.parse(row.raw).error);
    assert.deepEqual(sent, [[row.method, row.path, '0']]);
    node[key] = { access: resource ? 'resource' : 'generic', attempts: sent, exception: exc.constructor.name,
      status: exc.status, code: exc.code, param: exc.param, error_type: exc.type, trace: exc.requestID };
  }
}
console.log(JSON.stringify({tag:'node-'+version,node}));

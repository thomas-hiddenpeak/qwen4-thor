import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { pathToFileURL } from 'node:url';
const root = process.argv[2];
const { default: OpenAI } = await import(pathToFileURL(resolve(root, 'index.mjs')));
const version = 'node-' + JSON.parse(readFileSync(resolve(root, 'package.json'))).version;
const cases = {};
for (const [name, row] of Object.entries(JSON.parse(readFileSync(0, 'utf8')))) {
  const requests = [];
  const client = new OpenAI({ apiKey: 'fixture', baseURL: 'https://q4t.invalid/v1', maxRetries: 0,
    fetch: async (url, options) => {
      assert.equal(options.method, 'POST');
      assert.equal(String(url), 'https://q4t.invalid'+row.path);
      assert.equal(new Headers(options.headers).get('idempotency-key'), 'fixture');
      requests.push(JSON.parse(options.body));
      return new Response(JSON.stringify(row.response), {status: row.status,
        headers: {'Content-Type':'application/json'}});
    } });
  try {
    const page = await client.conversations.items.create(row.id, row.body,
      {headers: {'Idempotency-Key':'fixture'}});
    assert.equal(page.data.length, 1);
    assert.equal(page.has_more, false);
    const {id, call_id, output} = page.data[0];
    cases[name] = {status: 200, id, call_id, output};
  } catch (error) {
    assert.equal(error.status, row.status);
    cases[name] = {status: error.status, code: error.code, param: error.param};
  }
  assert.deepEqual(requests, [row.body]);
  cases[name].body = requests[0];
}
console.log(JSON.stringify({version, cases}));

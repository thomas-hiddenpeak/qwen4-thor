import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { pathToFileURL } from 'node:url';

const pkg = process.argv[2];
const { default: OpenAI } = await import(pathToFileURL(resolve(pkg, 'index.mjs')));
const version = JSON.parse(readFileSync(resolve(pkg, 'package.json'))).version;
const rows = JSON.parse(readFileSync(0, 'utf8')), calls = [];
for (const [index, row] of rows.entries()) {
  const client = new OpenAI({apiKey:row.tenant,baseURL:'https://q4t.invalid/v1', maxRetries:0,
    fetch:async(url, options) => {
      const req = new URL(url);
      assert.equal(req.origin, 'https://q4t.invalid');
      assert.equal(req.pathname, row.path);
      assert.equal(req.search, '');
      assert.equal(options.method, row.method);
      assert.equal(new Headers(options.headers).get('authorization'), 'Bearer ' + row.tenant);
      if (row.method === 'POST') assert.deepEqual(JSON.parse(options.body), row.patch);
      calls.push(row.status);
      return new Response(row.wire, {status: row.status, headers:{'content-type':'application/json'}});
    }});
  const api = row.path.startsWith('/v1/chat/') ? client.chat.completions : client.conversations;
  const id = row.path.split('/').at(-1);
  const expected = JSON.parse(row.wire);
  try {
    const result = row.method === 'POST' ? await api.update(id, row.patch) : await api.retrieve(id);
    assert.deepEqual(result, expected);
    assert.equal(result.id, id);
    assert.equal(row.status, 200);
  } catch (error) {
    if (![503,404].includes(row.status)) throw error;
    assert.equal(error.status, row.status);
    assert.equal(error.code, expected.error.code);
  }
  assert.equal(calls.length, index + 1);
}
console.log(JSON.stringify({sdk: 'node-' + version, calls}));

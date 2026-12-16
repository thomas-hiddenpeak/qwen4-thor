import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { pathToFileURL } from 'node:url';

const pkg = process.argv[2];
const { default: OpenAI } = await import(pathToFileURL(resolve(pkg, 'index.mjs')));
const version = JSON.parse(readFileSync(resolve(pkg, 'package.json'))).version;
const rows = JSON.parse(readFileSync(0, 'utf8')), gets = [];
const base = 'https://q4t.invalid';
for (const [index, row] of rows.entries()) {
  const target = new URL(row.path, base);
  const sdk = new OpenAI({ apiKey: row.tenant, baseURL: base + '/v1', maxRetries: 0,
    fetch: async (url, options) => {
      const req = new URL(url);
      assert.equal(req.origin, base);
      assert.equal(req.pathname, target.pathname);
      assert.deepEqual([...req.searchParams].sort(), [...target.searchParams].sort());
      assert.equal(options.method, 'GET');
      assert.equal(new Headers(options.headers).get('authorization'), 'Bearer ' + row.tenant);
      gets.push(row.status);
      return new Response(row.wire, {status: row.status, headers: {'content-type': 'application/json'}});
    } });
  const expected = JSON.parse(row.wire);
  try {
    const keys = target.pathname.split('/');
    if (keys[2] === 'responses') {
      const response = await sdk.responses.retrieve(keys.at(-1));
      const texts = expected.output.flatMap(item => item.type === 'message' ?
        item.content.filter(p => p.type === 'output_text').map(p => p.text) : []);
      assert.equal(texts.join(''), '792');
      assert.ok(!Object.hasOwn(expected, 'output_text'));
      assert.deepEqual(response, {...expected, output_text: texts.join('')});
    } else if (keys.at(-1) === 'items') {
      const query = Object.fromEntries(target.searchParams);
      if ('limit' in query) query.limit = Number(query.limit);
      const page = await sdk.conversations.items.list(keys[3], query);
      assert.deepEqual(page.data, expected.data);
      assert.equal(page.has_more, expected.has_more);
    } else {
      const item = await sdk.conversations.items.retrieve(keys.at(-1), {conversation_id: keys[3]});
      assert.deepEqual(item, expected);
    }
    assert.equal(row.status, 200);
  } catch (error) {
    assert.ok([400, 503, 404].includes(row.status), String(error));
    assert.equal(error.status, row.status);
    assert.equal(error.code, expected.error.code);
  }
  assert.equal(gets.length, index + 1);
}
console.log(JSON.stringify({sdk: 'node-' + version, gets}));

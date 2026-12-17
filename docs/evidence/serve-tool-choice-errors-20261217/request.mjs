import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { pathToFileURL } from 'node:url';

const root = process.argv[2];
const { default: OpenAI } = await import(pathToFileURL(resolve(root, 'index.mjs')));
const version = 'node-' + JSON.parse(readFileSync(resolve(root, 'package.json'))).version;
const cases = {};
for (const [name, row] of Object.entries(JSON.parse(readFileSync(0, 'utf8')))) {
  const calls = [];
  const api = new OpenAI({ apiKey: 'fixture', baseURL: 'https://q4t.invalid/v1', maxRetries: 0,
    fetch: async (input, options) => {
      assert.equal(options.method, 'POST');
      assert.equal(String(input), 'https://q4t.invalid' + row.path);
      calls.push(JSON.parse(options.body));
      return new Response(JSON.stringify(row.error), { status: row.status,
        headers: { 'Content-Type': 'application/json' } });
    } });
  try {
    if (name.startsWith('count-')) await api.responses.inputTokens.count(row.body);
    else await api.responses.create(row.body);
    assert.fail(name);
  } catch (error) {
    assert.equal(error.status, row.status);
    assert.equal(calls.length, 1);
    cases[name] = { body: calls[0], status: error.status, code: error.code, param: error.param };
  }
}
console.log(JSON.stringify({ version, cases }));

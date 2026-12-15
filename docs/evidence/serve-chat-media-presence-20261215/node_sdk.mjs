import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { pathToFileURL } from 'node:url';

const dir = resolve(process.argv[2]);
const { default: OpenAI } = await import(pathToFileURL(resolve(dir, 'index.mjs')));
const { version } = JSON.parse(readFileSync(resolve(dir, 'package.json')));
const observed = [];
const sdk = new OpenAI({
  apiKey: 'capture',
  baseURL: 'https://q4t.invalid/v1',
  maxRetries: 0,
  fetch: async (url, init) => {
    assert.equal(String(url), 'https://q4t.invalid/v1/chat/completions');
    assert.equal(init.method, 'POST');
    observed.push(JSON.parse(init.body));
    return new Response(JSON.stringify({ error: { message: 'capture only' } }),
                        { status: 400, headers: { 'Content-Type': 'application/json' } });
  },
});
const rows = {};
for (const [name, data] of Object.entries(JSON.parse(readFileSync(0, 'utf8')))) {
  await assert.rejects(async () => sdk.chat.completions.create(data), { status: 400 });
  assert.equal(observed.length, 1);
  rows[name] = { body: observed.pop(), extra: [] };
}
console.log(JSON.stringify({ version: 'node-' + version, rows }));

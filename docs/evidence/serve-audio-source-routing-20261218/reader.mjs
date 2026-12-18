import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { pathToFileURL } from 'node:url';
const [root, pkg] = process.argv.slice(2);
const { default: OpenAI } = await import(pathToFileURL(resolve(pkg, 'index.mjs')));
const { version } = JSON.parse(readFileSync(resolve(pkg, 'package.json')));
const { rows, id } = JSON.parse(readFileSync(0, 'utf8'));
const reader = await import(pathToFileURL(resolve(root, 'tools/examples/js/chat_client.mjs')));
const results = [];
for (const row of rows) {
  let calls = 0;
  const fetch = async (input, init) => {
    const req = new Request(input, init);
    assert.equal(req.method, 'GET');
    assert.equal(req.url, 'https://q4t.invalid/v1/chat/completions/' + id + '/messages');
    assert.equal(req.headers.get('x-stainless-retry-count'), '0');
    calls++;
    return new Response(JSON.stringify(row.wire), {status: row.status, headers: {'Content-Type': 'application/json'}});
  };
  const client = new OpenAI({apiKey: 'fixture', baseURL: 'https://q4t.invalid/v1', fetch, maxRetries: 0});
  let result;
  try {
    const page = await client.chat.completions.messages.list(id);
    assert.deepEqual(page.body, row.wire);
    const messages = reader.restoreStoredMessages(id, [page.body], {expectedCount: 1});
    assert.deepEqual(messages, row.messages);
    result = 'accepted';
  } catch (error) {
    if (error instanceof reader.ProtocolError) result = 'invalid';
    else if (error.status === 404) result = 'not_found';
    else throw error;
  }
  assert.equal(calls, 1);
  results.push(['async', row.label, result, calls]);
}
console.log(JSON.stringify({['node-' + version]: results}));

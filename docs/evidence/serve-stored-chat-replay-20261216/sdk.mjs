import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { pathToFileURL } from 'node:url';

const { ChatClient, makeRequest } =
  await import(pathToFileURL(resolve(process.argv[2], 'tools/examples/js/chat_client.mjs')));
const dir = resolve(process.argv[3]);
const { default: OpenAI } = await import(pathToFileURL(resolve(dir, 'index.mjs')));
const { version } = JSON.parse(readFileSync(resolve(dir, 'package.json')));
const rows = {};
for (const [name, { pages, key, count, expected }] of Object.entries(JSON.parse(readFileSync(0, 'utf8')))) {
  if (expected === null) continue;
  const gets = [], posts = [];
  const fetchImpl = async (url, init) => {
    const u = new URL(url);
    assert.equal(u.origin, 'https://q4t.invalid');
    if (init.method === 'GET') {
      assert.equal(u.pathname, '/v1/chat/completions/' + key + '/messages');
      const i = gets.length;
      const query = { order: 'asc', limit: '100' };
      if (i) query.after = pages[i - 1].last_id;
      assert.deepEqual(Object.fromEntries(u.searchParams), query);
      assert.ok(pages[i]);
      gets.push(u.search.slice(1));
      return Response.json(pages[i]);
    }
    assert.equal(init.method, 'POST');
    assert.equal(u.pathname, '/v1/chat/completions');
    posts.push(JSON.parse(init.body));
    return Response.json({ error: { message: 'capture only' } }, { status: 400 });
  };
  const options = { apiKey: 'capture', baseURL: 'https://q4t.invalid/v1' };
  const reader = new ChatClient(OpenAI, { ...options, fetchImpl });
  const messages = await reader.storedMessages(key, count == null ? {} : { expectedCount: count });
  assert.deepEqual(messages, expected);
  const request = makeRequest(messages);
  const sdk = new OpenAI({ ...options, maxRetries: 0, fetch: fetchImpl });
  await assert.rejects(sdk.chat.completions.create({ model:request.model, messages:request.messages }), { status:400 });
  assert.equal(gets.length, pages.length);
  assert.equal(posts.length, 1);
  rows[name] = { gets, sent: posts[0] };
}
console.log(JSON.stringify({version:'node-' + version, rows}));

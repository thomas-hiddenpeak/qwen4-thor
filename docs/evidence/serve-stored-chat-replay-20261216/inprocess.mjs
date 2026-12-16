import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { pathToFileURL } from 'node:url';

const { ChatClient, ProtocolError, restoreStoredMessages } =
  await import(pathToFileURL(resolve(process.argv[2], 'tools/examples/js/chat_client.mjs')));
const dir = resolve(process.argv[3]);
const { default: OpenAI } = await import(pathToFileURL(resolve(dir, 'index.mjs')));
const { version } = JSON.parse(readFileSync(resolve(dir, 'package.json')));
const results = {};
for (const [name, { pages, key, count }] of Object.entries(JSON.parse(readFileSync(0, 'utf8')))) {
  const original = structuredClone(pages);
  const queries = [];
  const api = new ChatClient(OpenAI, {
    baseURL: 'https://q4t.invalid/v1', apiKey: 'capture',
    fetchImpl: async (url, init) => {
      const u = new URL(url);
      assert.equal(u.pathname, '/v1/chat/completions/' + key + '/messages');
      assert.equal(u.origin, 'https://q4t.invalid');
      assert.equal(init.method, 'GET');
      assert.equal(new Headers(init.headers).get('authorization'), 'Bearer capture');
      const i = queries.length;
      const expected = { order: 'asc', limit: '100' };
      if (i) expected.after = pages[i - 1].last_id;
      assert.deepEqual(Object.fromEntries(u.searchParams), expected);
      queries.push(u.search.slice(1));
      assert.ok(pages[i]);
      return new Response(JSON.stringify(pages[i]), {headers:{ 'Content-Type':'application/json' }});
    },
  });
  const options = count == null ? {} : { expectedCount: count };
  async function run(fn) {
    try { return await fn(); }
    catch (error) { if (error instanceof ProtocolError) return null; throw error; }
  }
  const offline = await run(() => restoreStoredMessages(key, pages, options));
  const online = await run(() => api.storedMessages(key, options));
  assert.deepEqual(pages, original);
  results[name] = { online, offline, queries };
}
console.log(JSON.stringify({version:'node-' + version, rows:results}));

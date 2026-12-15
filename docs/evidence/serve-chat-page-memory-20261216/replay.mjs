import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { pathToFileURL } from 'node:url';

const { ChatClient } = await import(pathToFileURL(resolve(process.argv[2], 'tools/examples/js/chat_client.mjs')));
const dir = resolve(process.argv[3]);
const { default: OpenAI } = await import(pathToFileURL(resolve(dir, 'index.mjs')));
const { version } = JSON.parse(readFileSync(resolve(dir, 'package.json')));
const wire = JSON.parse(readFileSync(0, 'utf8'));
const cid = JSON.parse(wire['create.wire']).id;
const first = JSON.parse(wire['small.wire']).last_id;
const sequence = ['denied', 'small', 'denied', 'small', 'next'];
const requests = [];
const api = new ChatClient(OpenAI, {
  baseURL: 'https://q4t.invalid/v1', apiKey: 'capture',
  fetchImpl: async (url, init) => {
    const u = new URL(url);
    assert.equal(u.origin, 'https://q4t.invalid');
    assert.equal(u.pathname, '/v1/chat/completions/' + cid + '/messages');
    assert.equal(init.method, 'GET');
    const name = sequence[requests.length];
    requests.push(name);
    const query = { order: 'asc', limit: '100' };
    if ([3, 5].includes(requests.length)) query.after = first;
    assert.deepEqual(Object.fromEntries(u.searchParams), query);
    return new Response(wire[name + '.wire'], {
      headers: { 'Content-Type': 'application/json' }, status: name === 'denied' ? 503 : 200,
    });
  },
});
const read = () => api.storedMessages(cid, { expectedCount: 3 });
for (const count of [1, 3]) {
  await assert.rejects(read(), error => {
    assert.equal(error.status, 503);
    assert.equal(error.code, 'chat_page_memory_exhausted');
    assert.equal(error.capture.length, 1);
    assert.equal(error.capture[0].automatic_retry, false);
    return true;
  });
  assert.equal(requests.length, count);
}
assert.deepEqual(await read(), JSON.parse(wire['create.json']).messages);
assert.deepEqual(requests, sequence);
console.log(JSON.stringify({ reader: 'node-' + version, requests, errors: [503, 503], restored: true }));

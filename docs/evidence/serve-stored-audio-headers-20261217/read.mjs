import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { pathToFileURL } from 'node:url';

const [dir, sdk, label] = process.argv.slice(2);
const { ChatClient, ProtocolError, restoreStoredMessages } =
  await import(pathToFileURL(resolve(dir, 'tools/examples/js/chat_client.mjs')));
const { default: OpenAI } = await import(pathToFileURL(resolve(sdk, 'index.mjs')));
assert.equal('node-' + JSON.parse(readFileSync(resolve(sdk, 'package.json'))).version, label);

const results = {};
for (const [name, { id, pages, messages }] of Object.entries(JSON.parse(readFileSync(0, 'utf8')))) {
  let count = 0;
  const client = new ChatClient(OpenAI, { model: 'qwen3.8-flash-next', baseURL: 'https://q4t.invalid/v1',
    apiKey: 'fixture', fetchImpl: async (input, options) => {
      const url = new URL(input);
      assert.equal(options.method, 'GET');
      assert.ok(!options.body);
      assert.equal(new Headers(options.headers).get('authorization'), 'Bearer fixture');
      assert.equal(url.host, 'q4t.invalid');
      assert.equal(url.pathname, '/v1/chat/completions/' + id + '/messages');
      const query = { order: 'asc', limit: '100' };
      if (count) query.after = pages[count - 1].last_id;
      assert.deepEqual(Object.fromEntries(url.searchParams), query);
      return new Response(JSON.stringify(pages[count++]), { headers: { 'Content-Type': 'application/json' } });
    } });
  async function outcome(read) {
    try {
      assert.deepEqual(await read({ expectedCount: messages.length }), messages);
      return true;
    } catch (error) {
      if (!(error instanceof ProtocolError)) throw error;
      return false;
    }
  }
  const saved = await outcome(options => restoreStoredMessages(id, pages, options));
  const fetched = await outcome(options => client.storedMessages(id, options));
  assert.equal(saved, fetched);
  results[name] = [saved, fetched, count];
}
console.log(JSON.stringify(results));

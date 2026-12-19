import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { loadSdk } from '../../../tools/serve_protocol/sdk.mjs';

const { OpenAI, version } = loadSdk(process.argv[2], process.argv[3]);
const pages = JSON.parse(readFileSync(0, 'utf8'));
const reads = [], writes = [];
const client = new OpenAI({
  apiKey: 'fixture', baseURL: 'https://q4t.invalid/v1', maxRetries: 0,
  fetch: async (input, init) => {
    const request = new Request(input, init), url = new URL(request.url);
    if (request.method === 'GET') {
      assert.equal(url.pathname, '/v1/conversations/conv_history/items');
      reads.push(Object.fromEntries(url.searchParams));
      return Response.json(pages[reads.length - 1]);
    }
    assert.equal(request.method, 'POST');
    assert.equal(url.href, 'https://q4t.invalid/v1/responses');
    writes.push(await request.json());
    return Response.json({ object: 'response', id: 'resp_test', output: [], status: 'completed' });
  },
});
const full = process.argv[4] === 'visible';
const items = [];
for (const query of [{}, { after: pages[0].last_id }]) {
  if (full) query.include = ["message.input_image.image_url"];
  const page = await client.conversations.items.list('conv_history', { order: 'asc', limit: 2, ...query });
  items.push(...page.data);
}
const input = full ? items : items.map(({ id }) => ({ type: 'item_reference', id }));
await client.responses.create({ model: 'cpu', input });
console.log(JSON.stringify({ version, reads, writes, items }));

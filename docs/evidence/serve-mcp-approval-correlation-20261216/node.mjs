import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { pathToFileURL } from 'node:url';

const [pkg, module, variant] = process.argv.slice(2);
const { default: OpenAI } = await import(pathToFileURL(resolve(pkg, 'index.mjs')));
const reader = await import(pathToFileURL(resolve(module)));
const { version } = JSON.parse(readFileSync(resolve(pkg, 'package.json')));
const cases = {};
for (const [name, row] of Object.entries(JSON.parse(readFileSync(0, 'utf8')))) {
  const calls = [];
  const previous = JSON.parse(row.prior).id;
  const sdk = new OpenAI({
    apiKey: 'fixture', baseURL: 'https://q4t.invalid/v1', maxRetries: 0,
    fetch: async (url, init) => {
      const target = new URL(url);
      assert.equal(target.host, 'q4t.invalid');
      assert.equal(target.search, '');
      const headers = { 'content-type': 'application/json' };
      if (!calls.length) {
        assert.equal(init.method, 'GET');
        assert.equal(target.pathname, '/v1/responses/' + previous);
        calls.push('prior');
        return new Response(row.prior, { headers });
      }
      calls.push(init.method);
      if (init.method === 'POST') {
        assert.deepEqual(calls, ['prior', 'POST']);
        assert.equal(target.pathname, '/v1/responses');
        assert.deepEqual(JSON.parse(init.body), row.request);
        return new Response(row.stream, { headers: { 'content-type': 'text/event-stream' } });
      }
      assert.equal(init.method, 'GET');
      assert.equal(target.pathname, '/v1/responses/' + row.id);
      assert.deepEqual(calls, row.mode === 'json' ? ['prior', 'GET'] : ['prior', 'POST', 'GET']);
      return new Response(row.saved, { headers });
    },
  });
  const cursor = new reader.ResponseStreamCursor(row.id, row.mode === 'suffix' ? 5 : null);
  const prior = await sdk.responses.retrieve(previous);
  reader.readResponseResource(prior, { request: row.initial, responseId: previous });
  const proposal = prior.output.at(-1);
  assert.equal(proposal.type, 'mcp_approval_request');
  const options = { request: row.request, responseId: row.id };
  if (variant !== 'before' && !row.inline) options.mcpApprovalRequests = [proposal];
  try {
    const item = row.mode === 'json' ?
      reader.readResponseResource(await sdk.responses.retrieve(row.id), options) :
      await reader.readResponseTerminal(await sdk.responses.create(row.request), {
        ...options, cursor, retrieveStored: id => sdk.responses.retrieve(id),
      });
    assert.deepEqual(reader.responseClientCalls(item, options), []);
    if (row.request.text) assert.equal(reader.responseStructuredText(item, options), item.output.at(-1).content[0].text);
    cases[name] = { node: [item.status, item.id, calls, cursor.sequence_number] };
  } catch (error) {
    if (!(error instanceof reader.ResponseStreamProtocolError)) throw error;
    cases[name] = { node: ['rejected', error.response_id, calls, cursor.sequence_number] };
  }
}
console.log(JSON.stringify({ version, cases }));

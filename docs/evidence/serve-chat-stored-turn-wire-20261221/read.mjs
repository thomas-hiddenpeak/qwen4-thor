import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { pathToFileURL } from 'node:url';

const { ChatClient, ProtocolError } = await import(pathToFileURL(resolve(process.argv[2], 'tools/examples/js/chat_client.mjs')));
const { default: OpenAI } = await import(pathToFileURL(resolve(process.argv[3], 'index.mjs')));
const { version } = JSON.parse(readFileSync(resolve(process.argv[3], 'package.json')));
const results = {};
for (const [key, row] of Object.entries(JSON.parse(readFileSync(0, 'utf8')))) {
  const request = structuredClone(row.request);
  let gets = 0;
  const api = new ChatClient(OpenAI, {
    baseURL: 'https://q4t.invalid/v1', apiKey: 'fixture',
    fetchImpl: async (url, init) => {
      const u = new URL(url);
      assert.equal(init.method, 'GET');
      assert.equal(u.origin, 'https://q4t.invalid');
      assert.equal(u.pathname, '/v1/chat/completions/' + row.id + (gets ? '/messages' : ''));
      const check = gets ? row.tag : row.expected;
      assert.deepEqual(u.searchParams.getAll('q4t_history_id'), check ? [check] : []);
      assert.ok(gets < row.wire.length);
      if (gets) {
        assert.equal(u.searchParams.get('limit'), String(row.size));
        assert.equal(u.searchParams.get('order'), 'asc');
        assert.deepEqual(u.searchParams.getAll('after'), gets > 1 ? [JSON.parse(row.wire[gets-1]).last_id] : []);
      }
      const tag = gets === row.switch ? 'b'.repeat(32) : row.tag;
      return new Response(row.wire[gets++], { headers: {
        'content-type': 'application/json', 'x-q4t-chat-history': tag } });
    },
  });
  try {
    const turn = await api.storedTurn(row.id, request, { pageSize: row.size, expectedHistoryId: row.expected });
    assert.equal(turn.historyId, row.tag);
    assert.deepEqual(turn.messages, row.stored);
    assert.equal(turn.completion.finish_reason, row.finish);
    assert.deepEqual(turn.completion.message, JSON.parse(row.wire[0]).choices[0].message);
    results[key] = [gets, row.finish];
  } catch (e) {
    if (!(e instanceof ProtocolError)) throw e;
    results[key] = [gets, e.message];
  }
  assert.deepEqual(request, row.request);
}
console.log(JSON.stringify({ ['node-' + version]: { async: results } }));

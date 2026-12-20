// Pass wire numbers through Fetch as bytes, including values the SDK would round.
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { pathToFileURL } from 'node:url';
import { loadSdk } from '../../../tools/serve_protocol/sdk.mjs';

const { OpenAI, version } = loadSdk(process.argv[3], process.argv[4]);
const { ChatClient, ProtocolError, restoreStoredMessages, parseJson, stringifyJson } =
  await import(pathToFileURL(process.argv[2] + '/tools/examples/js/chat_client.mjs'));
const rows = JSON.parse(readFileSync(0, 'utf8'));
const calls = [], accepted = {};
for (const [key, { id, page, request }] of Object.entries(rows)) {
  const api = new ChatClient(OpenAI, { baseURL: 'https://q4t.invalid/v1', apiKey: 'fixture',
    fetchImpl: async (url, init) => {
      assert.equal(init.method, 'GET');
      const path = new URL(url);
      assert.equal(path.pathname, '/v1/chat/completions/' + id + '/messages');
      assert.equal(path.searchParams.get('order'), 'asc');
      calls.push(key);
      return new Response(page, { headers: { 'Content-Type': 'application/json' } });
    } });
  const parsed = parseJson(page, { exactNumbers: true });
  const snapshot = stringifyJson(parsed);
  const read = async action => {
    try { return await action(); }
    catch (error) { if (!(error instanceof ProtocolError)) throw error; return false; }
  };
  const actual = await read(() => api.storedMessages(id, { expectedCount: 1 }));
  assert.deepEqual(await read(() => restoreStoredMessages(id, [parsed], { expectedCount: 1 })), actual);
  assert.equal(stringifyJson(parsed), snapshot);
  if (actual) assert.deepEqual(actual,
    parseJson(request, { exactNumbers: true }).messages, key);
  accepted[key] = !!actual;
}
assert.deepEqual(calls, Object.keys(rows));
console.log(JSON.stringify({ version, gets: calls.length, accepted }));

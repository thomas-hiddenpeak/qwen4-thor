/** Read the same recorded approvals through the Node SDK, without a server. */
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { pathToFileURL } from 'node:url';

const [root, pkg] = process.argv.slice(2);
const { default: OpenAI } = await import(pathToFileURL(resolve(pkg, 'index.mjs')));
const { version } = JSON.parse(readFileSync(resolve(pkg, 'package.json')));
const api = await import(pathToFileURL(resolve(root, 'tools/serve_responses/stream_client.mjs')));
const node = {};
for (const [name, row] of Object.entries(JSON.parse(readFileSync(0, 'utf8')))) {
  const { beta, mode, rid, request, history: toolHistory } = row;
  const query = beta ? { beta: 'true' } : {};
  if (mode !== 'get') query.stream = 'true';
  if (mode === 'suffix') query.starting_after = '5';
  const calls = [];
  const client = new OpenAI({
    apiKey: 'fixture', baseURL: 'https://q4t.invalid/v1', maxRetries: 0,
    fetch: async (target, init) => {
      const url = new URL(target);
      assert.equal(url.origin + url.pathname, 'https://q4t.invalid/v1/responses/' + rid);
      assert.deepEqual([...url.searchParams].sort(), Object.entries(query).sort());
      calls.push(init.method);
      return mode === 'get' ? Response.json(row.reply) :
        new Response(row.wire, { headers: { 'content-type': 'text/event-stream' } });
    },
  });
  const cursor = new api.ResponseStreamCursor(rid, mode === 'suffix' ? 5 : null);
  let state, value;
  try {
    value = mode === 'get' ?
      await api.retrieveStoredResponse(client, request, { responseId: rid, toolHistory, beta }) :
      await api.resumeStoredResponse(client, request, { cursor, toolHistory, beta });
  } catch (e) {
    if (!(e instanceof api.ResponseStreamProtocolError)) throw e;
    assert.equal(e.response_id, rid);
    state = 'rejected';
  }
  if (value) {
    assert.equal(value.id, rid);
    assert.deepEqual(api.responseClientCalls(value, { request, toolHistory }), []);
    state = value.status;
  }
  assert.deepEqual(calls, ['GET']);
  node[name] = [state, cursor.terminal, cursor.sequence_number];
}
console.log(JSON.stringify({ version, node }));

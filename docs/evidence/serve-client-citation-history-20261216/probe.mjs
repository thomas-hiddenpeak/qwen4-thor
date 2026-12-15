import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { pathToFileURL } from 'node:url';
import { resolve } from 'node:path';
const { loadSdk } = await import(pathToFileURL(resolve('tools/serve_protocol/sdk.mjs')));

const { OpenAI } = loadSdk(process.argv[3], process.argv[4]);
const { ChatClient, ProtocolError, prepareToolCalls, appendToolResults } =
  await import(pathToFileURL(resolve(process.argv[2], 'tools/examples/js/chat_client.mjs')));
const rows = [];
for (const { wire, body, name, key, messages } of JSON.parse(readFileSync(0, 'utf8'))) {
  let posts = 0, checks = 0;
  const api = new ChatClient(OpenAI, { baseURL: 'http://127.0.0.1/v1',
    fetchImpl: async (_url, init) => {
      posts++;
      assert.equal(init.method, 'POST');
      assert.deepEqual(JSON.parse(init.body), body);
      return new Response(wire, { headers: {
        'Content-Type': body.stream ? 'text/event-stream' : 'application/json' } });
    } });
  let accepted = false;
  try {
    const result = await api.chat(body);
    const validators = { [name]() { checks++; } };
    const plan = prepareToolCalls(result, validators, validators);
    assert.equal(plan.length, 1);
    assert.equal(plan[0].call_id, key);
    assert.equal(plan[0].name, name);
    assert.deepEqual(appendToolResults([], result, { [key]: 'ok' }), messages);
    accepted = true;
  } catch (error) {
    if (!(error instanceof ProtocolError)) throw error;
  }
  assert.equal(posts, 1);
  assert.equal(checks, Number(accepted));
  rows.push(accepted);
}
process.stdout.write(JSON.stringify(rows));

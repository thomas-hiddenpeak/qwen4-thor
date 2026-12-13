import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { ChatClient, ProtocolError, appendToolErrors, appendToolResults,
  prepareToolCalls } from '../../../tools/examples/js/chat_client.mjs';
import { loadSdk } from '../../../tools/serve_protocol/sdk.mjs';

const { OpenAI } = loadSdk(process.argv[2], process.argv[3]);
const cases = JSON.parse(readFileSync(0, 'utf8'));
const histories = [];
for (const { body, wire, history, results, feedback } of cases) {
  let posts = 0;
  const api = new ChatClient(OpenAI, { baseURL: 'http://127.0.0.1/v1', model: body.model,
    fetchImpl: async (_url, init) => {
      posts++;
      assert.equal(init.method, 'POST');
      assert.deepEqual(JSON.parse(init.body), body);
      return new Response(wire, { headers: { 'Content-Type': 'text/event-stream' } });
    } });
  const result = await api.chat(body, { preserveToolArguments: feedback });
  assert.equal(posts, 1);
  if (feedback) {
    assert.throws(() => prepareToolCalls(result, { read_project_record: assert.fail }), ProtocolError);
    histories.push(appendToolErrors(history, result, results));
  } else {
    histories.push(appendToolResults(history, result, results));
  }
}
process.stdout.write(JSON.stringify(histories));

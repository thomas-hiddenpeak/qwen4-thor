import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {resolve} from 'node:path';
import {pathToFileURL} from 'node:url';
import {loadSdk} from '../../../tools/serve_protocol/sdk.mjs';

const {ChatClient, prepareToolCalls, ProtocolError} = await import(pathToFileURL(
  resolve(process.argv[2], 'tools/examples/js/chat_client.mjs')));
const {OpenAI, version} = loadSdk(process.argv[3], process.argv[4]);
const rows = {};
for (const [key, fixture] of Object.entries(JSON.parse(readFileSync(0, 'utf8')))) {
  let validations = 0, attempts = 0, outcome;
  const check = () => { validations++; };
  const registry = {read: check, read_more: check};
  const chat = new ChatClient(OpenAI, {baseURL: 'https://fixture.invalid/v1',
    fetchImpl: async (url, init) => {
      attempts++;
      assert.equal(String(url), 'https://fixture.invalid/v1/chat/completions');
      assert.deepEqual(JSON.parse(init.body), fixture.body);
      return new Response(fixture.wire, {headers: {'content-type': 'text/event-stream'}});
    }});
  try {
    const result = await chat.chat(fixture.body);
    outcome = result.finish_reason === 'stop' ? result.message.content :
      prepareToolCalls(result, registry, registry).map(call => call.name);
  } catch (err) {
    if (key === 'stream-error' && err.message.includes('fixture interrupted')) outcome = 'interrupted';
    else if (err instanceof ProtocolError) outcome = err.message;
    else throw err;
  }
  rows[key] = {outcome, validations, attempts};
}
console.log(JSON.stringify({tag: 'node-' + version, rows}));

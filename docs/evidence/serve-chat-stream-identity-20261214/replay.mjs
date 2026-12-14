// Replay a recorded stream through the wire reader or one explicitly pinned SDK.
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { pathToFileURL } from 'node:url';
import { loadSdk } from '../../../tools/serve_protocol/sdk.mjs';

const { ChatClient, parseSseWire, prepareToolCalls } = await import(pathToFileURL(process.argv[2]));
const sdk = process.argv[3] && loadSdk(process.argv[3], process.argv[4]);
const results = {};
for (const [key, stream] of Object.entries(JSON.parse(readFileSync(0, 'utf8')))) {
  const raw = Buffer.from(stream);
  let attempts = 0;
  try {
    const turn = sdk ? await new ChatClient(sdk.OpenAI, {
      fetchImpl: async () => {
        ++attempts;
        return new Response(raw, { headers: { 'content-type': 'text/event-stream' } });
      },
    }).chat({ model: 'qwen3.8-flash-next', stream: true, stream_options: { include_usage: true },
      messages: [{ role: 'user', content: 'fixture' }] }) : parseSseWire(raw).result;
    results[key] = prepareToolCalls(turn, { read_project_record() {} });
  } catch (error) {
    if (sdk) {
      assert.equal(error.capture.length, 1);
      assert.deepEqual(error.capture[0].raw, raw);
      assert.equal(error.capture[0].automatic_retry, false);
    }
    results[key] = error.constructor.name;
  }
  assert.equal(attempts, sdk ? 1 : 0);
}
console.log(JSON.stringify(results));

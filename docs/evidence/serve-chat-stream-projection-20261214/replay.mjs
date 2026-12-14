// The SDK consumes recorded bodies through injected Fetch, with retries disabled.
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { pathToFileURL } from 'node:url';
import { loadSdk } from '../../../tools/serve_protocol/sdk.mjs';

const { OpenAI, version } = loadSdk(process.argv[2], process.argv[3]);
const rows = JSON.parse(readFileSync(0, 'utf8'));
const results = {};
for (const [i, path] of process.argv.slice(4).entries()) {
  const { ChatClient, ProtocolError } = await import(pathToFileURL(path));
  const outcomes = {};
  for (const { label, body, raw, mime } of rows) {
    const sent = [];
    const api = new ChatClient(OpenAI, { baseURL: 'http://127.0.0.1:1/v1',
      fetchImpl: async (url, init) => {
        sent.push(JSON.parse(init.body));
        return new Response(raw, { headers: { 'content-type': mime } });
      } });
    let outcome;
    try {
      const reply = await api.chat(body);
      assert.equal(reply.finish_reason, 'stop');
      outcome = reply.message.content.trim();
    } catch (e) {
      if (i !== 3 && label.startsWith('mode_') && e instanceof TypeError &&
          e.message === 'result is not async iterable' && e.capture?.[0]?.status === 200) {
        outcome = 'not_async_iterable';
      } else if (e instanceof ProtocolError) outcome = 'invalid';
      else if (e instanceof OpenAI.APIError && e.code === 'explicit_cancel') {
        assert.equal(e.capture[0].status, 200);
        assert.equal(e.capture[0].automatic_retry, false);
        outcome = e.code;
      } else throw e;
    }
    if (sent.length) assert.deepEqual(sent, [body]);
    outcomes[label] = [outcome, sent.length];
  }
  results[['original', 'primary', 'fallback', 'candidate'][i]] = outcomes;
}
console.log(JSON.stringify({ version, results }, null, 2));

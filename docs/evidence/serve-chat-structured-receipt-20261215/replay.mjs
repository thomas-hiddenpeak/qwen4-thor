// The SDK consumes recorded bodies through injected Fetch, with retries disabled.
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { pathToFileURL } from 'node:url';
import { loadSdk } from '../../../tools/serve_protocol/sdk.mjs';

const { OpenAI, version } = loadSdk(process.argv[2], process.argv[3]);
const input = readFileSync(0, 'utf8');
const results = {};
for (const [i, path] of process.argv.slice(4).entries()) {
  const { ChatClient, ProtocolError, ExactJsonNumber } = await import(pathToFileURL(path));
  // The original schema uses an integer above Number.MAX_SAFE_INTEGER.
  const exact = (key, value, context) => Number.isInteger(value) && !Number.isSafeInteger(value)
    ? new ExactJsonNumber(context.source) : value;
  const rows = JSON.parse(input, exact);
  const outcomes = {};
  for (const { label, body, raw, mime } of rows) {
    const sent = [];
    const api = new ChatClient(OpenAI, { baseURL: 'http://127.0.0.1:1/v1',
      fetchImpl: async (url, init) => {
        sent.push(JSON.parse(init.body, exact));
        return new Response(raw, { headers: { 'content-type': mime } });
      } });
    let outcome;
    try {
      const reply = await api.chat(body);
      assert.ok(reply);
      outcome = 'ok';
    } catch (e) {
      if (label === 'truncated' && (e.remote?.code ?? e.code ?? e.error?.code) === 'structured_output_incomplete') {
        outcome = 'structured_output_incomplete';
      } else if (e instanceof ProtocolError) outcome = 'invalid';
      else throw e;
    }
    if (sent.length) assert.deepEqual(sent, [body]);
    outcomes[label] = [outcome, sent.length];
  }
  results[['original', 'primary', 'fallback', 'candidate'][i]] = outcomes;
}
console.log(JSON.stringify({ version, results }, null, 2));

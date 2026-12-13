import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { gunzipSync } from 'node:zlib';
import { ChatClient } from '../../../tools/examples/js/chat_client.mjs';
import { loadSdk } from '../../../tools/serve_protocol/sdk.mjs';

const [directory, version] = process.argv.slice(2);
const { OpenAI } = loadSdk(directory, version);
const read = name => JSON.parse(gunzipSync(readFileSync(new URL(name, import.meta.url))));
const old = read('../serve-chat-audio-cache-20261214/http.json.gz').preflight;
const rows = [{ ...old, path: old.path.slice('/v1'.length), status: old.http }, ...read('audio-http.json.gz'), ...read('combined-http.json.gz')];
const results = [];
for (const row of rows) {
  let sent = 0;
  const client = new ChatClient(OpenAI, {
    baseURL: 'http://fixture.invalid/v1', model: row.request.model,
    fetchImpl: async (url, init) => {
      assert.equal(new URL(url).pathname, '/v1' + row.path);
      assert.equal(init.method, 'POST');
      const expected = structuredClone(row.request);
      if (row.path === '/chat/preflight') {
        expected.include_prompt ??= false;
        expected.include_token_ids ??= false;
      }
      assert.deepEqual(JSON.parse(init.body), expected);
      sent++;
      return new Response(row.response, { status: row.status, headers: { 'content-type': 'application/json' } });
    },
  });
  const raw = JSON.parse(row.response);
  let outcome;
  if (row.path === '/chat/completions') {
    const answer = await client.chat(row.request);
    assert.equal(answer.message.content, '交易');
    outcome = answer.message.content;
  } else {
    const request = () => client.preflight(row.request.request, { protocolSha256: raw.protocol_source_sha256,
      includePrompt: row.request.include_prompt ?? false, includeTokenIds: row.request.include_token_ids ?? false });
    if (row.status === 200) {
      const value = await request();
      assert.deepEqual(value, raw);
      outcome = value.object;
    } else {
      await assert.rejects(request(), error => error.status === row.status && error.code === raw.error.code);
      outcome = raw.error.code;
    }
  }
  assert.equal(sent, 1);
  results.push([row.status, outcome]);
}
console.log(JSON.stringify({ sdk: 'node-' + version, results }));

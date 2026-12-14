// Use the exact Python wire fixtures. Never open a socket.
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { pathToFileURL } from 'node:url';
import { loadSdk } from '../../../tools/serve_protocol/sdk.mjs';
import { ChatClient } from '../../../tools/examples/js/chat_client.mjs';

const { OpenAI, version } = loadSdk(process.argv[2], process.argv[3]);
const packagedCancel = [];
for (const path of process.argv.slice(4)) {
  const installed = await import(pathToFileURL(path));
  packagedCancel.push(typeof installed.ChatClient.prototype.cancel === 'function');
}
const expected = { request_id: 'user-1', cancel_token: 'a'.repeat(64) };
const results = {};
const trace = 'unrelated-control-request';
for (const [key, status, mime, raw] of JSON.parse(readFileSync(0, 'utf8'))) {
  let calls = 0;
  const api = new ChatClient(OpenAI, { baseURL: 'https://localhost/private/v1',
    apiKey: 'example-test-only', fetchImpl: async (url, init) => {
      assert.equal(String(url), 'https://localhost/private/v1/requests/cancel');
      assert.equal(init.method, 'POST');
      assert.deepEqual(JSON.parse(init.body), expected);
      calls++;
      return new Response(raw, { status,
        headers: { 'content-type': mime, 'x-request-id': trace } });
    } });
  let reply;
  try {
    reply = await api.cancel({ ...expected, messages: [{ role: 'user', content: 'private' }] });
    results[key] = 'accepted';
  } catch (err) {
    if (err.status === 404) {
      assert.equal(err.code, 'request_not_found');
      results[key] = 'remote';
    } else {
      assert.match(err.message, /cancel|content type|byte limit|duplicate|status/);
      results[key] = 'invalid';
    }
  }
  if (results[key] === 'accepted') assert.deepEqual(reply, { cancel_requested: true });
  assert.equal(calls, 1);
}
console.log(JSON.stringify({ version, packagedCancel, results }, null, 2));

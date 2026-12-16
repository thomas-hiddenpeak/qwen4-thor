import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { pathToFileURL } from 'node:url';
const [root, library, path, version] = process.argv.slice(2);
const { loadSdk } = await import(pathToFileURL(root + '/tools/serve_protocol/sdk.mjs'));
const { ChatClient, ProtocolError } = await import(pathToFileURL(library + '/tools/examples/js/chat_client.mjs'));
const { OpenAI } = loadSdk(path, version);
const { request, cid, cases, call } = JSON.parse(readFileSync(0, 'utf8'));
const results = {};
for (const row of cases) {
  let count = 0;
  const api = new ChatClient(OpenAI, {baseURL: 'https://q4t.invalid/v1', fetchImpl: async (url, init) => {
    assert.equal(new URL(url).origin, 'https://q4t.invalid');
    count++;
    return new Response(row.raw, {status:row.status,headers:row.headers});
  }});
  try {
    if (row.mode === 'cancel') assert.deepEqual(await api.cancel(request), {cancel_requested:true});
    else if (row.mode === 'history') assert.deepEqual(await api.storedMessages(cid), request.messages);
    else {
      const got = await api.chat({...request,stream:row.mode==='sse'});
      assert.deepEqual(got.message.tool_calls,[call]);
    }
    results[row.name]=true;
  } catch (e) {
    assert.ok(e instanceof ProtocolError, String(e));
    assert.ok(e.capture[0].transport_eof && !e.capture[0].automatic_retry);
    results[row.name]=e.message;
  }
  assert.equal(count,1);
}
console.log(JSON.stringify(results));

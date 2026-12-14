// Pass the original bytes through a pinned SDK's fetch, with no network.
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { gunzipSync } from 'node:zlib';
import { loadSdk } from '../../../tools/serve_protocol/sdk.mjs';
import { ChatClient, prepareToolCalls, appendToolResults } from '../../../tools/examples/js/chat_client.mjs';

const [directory, version] = process.argv.slice(2);
const {OpenAI} = loadSdk(directory, version);
const rows = JSON.parse(gunzipSync(readFileSync(new URL('http.json.gz',import.meta.url)))).exchanges;
const requests = Object.fromEntries(rows.map(r => [r.name, JSON.parse(Buffer.from(r.request,'base64'))]));
const summary = {};
for (const row of rows) {
  const body = requests[row.name];
  const raw = Buffer.from(row.response,'base64');
  let attempts = 0;
  const client = new ChatClient(OpenAI, {fetchImpl: async (url, init) => {
    ++attempts;
    assert.deepEqual(JSON.parse(init.body), body);
    return new Response(raw, {status:row.status, headers:{'content-type':row.media}});
  }});
  const reply = await client.chat(body);
  assert.equal(attempts,1);
  assert.ok(reply.raw.equals(raw));
  if (row.name === 'answer') {
    assert.equal(reply.finish_reason, 'stop');
    summary.answer = reply.message.content.trim();
    continue;
  }
  assert.equal(reply.finish_reason, 'tool_calls');
  assert.equal(reply.message.function_call, undefined);
  const plans = prepareToolCalls(reply, {read_project_record() {}});
  assert.equal(plans.length, row.name === 'named' ? 1 : 2);
  const ids = plans.map(p => p.call_id);
  assert.ok(ids.every(i => i && i !== 'read_project_record'));
  assert.equal(new Set(ids).size, plans.length);
  summary[row.name] = plans.map(p => p.arguments.path);
  if (row.name === 'stream') {
    const active = requests.answer.messages.slice(0, -1);
    const feedback = Object.fromEntries(active.slice(-2).reverse().map(r => [r.tool_call_id, r.content]));
    assert.deepEqual(appendToolResults(body.messages, reply, feedback), active);
    assert.throws(() => appendToolResults(body.messages, reply, {read_project_record:'wrong'}));
  }
}
console.log(JSON.stringify({version, summary}, null, 2));

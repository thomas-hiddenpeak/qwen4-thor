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
  if (['json','stream','migrate'].includes(row.name)) {
    const parallel = row.name === 'migrate';
    const calls = prepareToolCalls(reply, {read_project_record() {}});
    assert.equal(calls.length,parallel ? 2 : 1);
    assert.equal(reply.finish_reason,parallel ? 'tool_calls' : 'function_call');
    const active = (parallel ? requests.both : requests.answer).messages.slice(0,-1);
    const results = Object.fromEntries(active.slice(-calls.length).map(r => [r.tool_call_id ?? r.name, r.content]));
    const next = appendToolResults(body.messages, reply, results);
    if (row.name !== 'json') assert.deepEqual(next, active);
    else assert.deepEqual(next.at(-1), active.at(-1));
    summary[row.name] = calls.map(call => call.arguments.path);
  } else {
    assert.equal(reply.finish_reason,'stop');
    summary[row.name] = reply.message.content.trim();
  }
}
console.log(JSON.stringify({version, summary}, null, 2));

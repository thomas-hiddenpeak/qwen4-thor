import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { gunzipSync } from 'node:zlib';
import { loadSdk } from '../../../tools/serve_protocol/sdk.mjs';
import { ChatClient, prepareToolCalls, appendToolResults } from '../../../tools/examples/js/chat_client.mjs';
import { migrateLegacyFunctions as convert } from '../../../tools/examples/js/legacy_tools.mjs';

const load = relative => JSON.parse(gunzipSync(readFileSync(new URL(relative, import.meta.url))));
const [directory, version] = process.argv.slice(2);
const {OpenAI} = loadSdk(directory, version);
const old = load('../serve-chat-tool-presence-20261214/observed.json.gz');
const source = old['legacy/modern.strict'].request;
const checked = [];
for (const [name, controls] of Object.entries({
  serial:{}, auto:{parallel_tool_calls:true}, none:{parallel_tool_calls:true,function_call:'none'},
  named:{parallel_tool_calls:true,function_call:{name:'read_project_record'}},
  stream:{parallel_tool_calls:true,stream:true,stream_options:{include_usage:true}},
})) {
  assert.deepEqual(convert({...source, ...controls}), old['migrate/'+name].request);
  checked.push(name);
}
const rows = load('../serve-legacy-strict-20261214/http.json.gz').exchanges.slice(-2);
const [batch, final] = rows.map(r => JSON.parse(Buffer.from(r.request,'base64')));
const {tools,tool_choice,...prior} = batch;
const modern = convert({...prior,functions:tools.map(t => t.function)});
// Apply the operator's additional restriction explicitly before transmission.
modern.tool_choice = tool_choice;
assert.deepEqual(modern, batch);
const requests = [];
const client = new ChatClient(OpenAI, {fetchImpl: async (url, init) => {
  const row = rows[requests.length];
  assert.deepEqual(JSON.parse(init.body), JSON.parse(Buffer.from(row.request,'base64')));
  requests.push(row.request_sha256);
  return new Response(Buffer.from(row.response,'base64'), {status:row.status,headers:{'content-type':row.media}});
}});
const reply = await client.chat(modern);
const calls = prepareToolCalls(reply, {read_project_record() {}}).map(c => c.call_id);
assert.equal(new Set(calls).size,2);
const results = Object.fromEntries(final.messages.filter(m => m.role === 'tool').map(m => [m.tool_call_id, m.content]));
const history = appendToolResults(modern.messages, reply, results);
assert.deepEqual(history,final.messages.slice(0,-1));
const answer = await client.chat({...final, messages:[...history, final.messages.at(-1)]});
assert.equal(answer.finish_reason, 'stop');
assert.equal(requests.length,2);
console.log(JSON.stringify({version, requests, calls, answer:answer.message.content, checked},null,2));

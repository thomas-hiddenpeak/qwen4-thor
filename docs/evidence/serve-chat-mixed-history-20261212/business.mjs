import assert from 'node:assert/strict';
import { readFileSync, writeFileSync } from 'node:fs';
import { loadSdk } from '../../../tools/serve_protocol/sdk.mjs';

const cfg = JSON.parse(readFileSync(0, 'utf8'));
const { OpenAI } = loadSdk(cfg.sdk, '7.47.0');
const base = new URL(cfg.base);
assert.equal(base.protocol, 'https:');
assert.equal(base.hostname, '127.0.0.1');
const wire = [];
function client(name) {
  return new OpenAI({baseURL: cfg.base, apiKey: cfg.keys[name], maxRetries: 0, timeout: 40000,
    fetch: async (input, init) => {
      const req = new Request(input, init);
      const url = new URL(req.url);
      assert.equal(url.origin, base.origin);
      assert.ok(wire.length < 9);
      const request = req.method === 'POST' ? await req.clone().json() : null;
      const result = await fetch(req, {redirect: 'error'});
      const body = await result.clone().text();
      wire.push({principal: name, method: req.method, path: url.pathname + url.search,
        request, status: result.status, media: result.headers.get('content-type'), body});
      writeFileSync(cfg.wire, JSON.stringify(wire));
      return result;
    }});
}

const api = client('alpha');
const other = client('beta');
const parts = [
  {type: 'text', text: 'Reviewed. '}, {type: 'refusal', refusal: 'No '},
  {type: 'text', text: 'Read access granted.'}, {type: 'refusal', refusal: 'writes.'},
];
const history = [
  {role: 'user', content: 'Record the allowed operations in these project notes.'},
  {role: 'assistant', content: parts},
  {role: 'user', content: 'Use read_release to read the registered project revision.'},
];
const options = {model: 'qwen3.8-flash-next', max_completion_tokens: 96, temperature: 0,
  seed: 42, enable_thinking: false};
const functionTool = {name: 'read_release', description: 'Read the registered q4t project revision.',
  parameters: {type: 'object', properties: {}, required: [], additionalProperties: false}};
const initial = await api.chat.completions.create({...options, messages: history,
  tools: [{type: 'function', function: functionTool}], parallel_tool_calls: false,
  tool_choice: {type: 'function', function: {name: 'read_release'}}});
const decision = initial.choices[0];
assert.equal(decision.finish_reason, 'tool_calls');
assert.equal(decision.message.tool_calls.length, 1);
const call = decision.message.tool_calls[0];
assert.equal(call.function.name, functionTool.name);
assert.deepEqual(JSON.parse(call.function.arguments), {});
assert.ok(call.id);
const revision = JSON.parse(readFileSync(cfg.policy, 'utf8')).state.policy.revision;
const report = {revision};
const messages = [...history, {role: 'assistant', content: null, tool_calls: [call]},
  {role: 'tool', tool_call_id: call.id, content: JSON.stringify(report)},
  {role: 'user', content: 'Return the revision from the tool result as a JSON object with the integer field revision.'}];
const response_format = {type: 'json_schema', json_schema: {name: 'registered_revision', strict: true,
  schema: {type: 'object', properties: {revision: {type: 'integer'}}, required: ['revision'], additionalProperties: false}}};
const body = {...options, messages, response_format};
const json = await api.chat.completions.create({...body, store: true});
assert.equal(json.choices[0].finish_reason, 'stop');
assert.deepEqual(JSON.parse(json.choices[0].message.content), report);
let text = '';
const finishes = [];
let used;
for await (const chunk of await api.chat.completions.create({...body, stream: true,
    stream_options: {include_usage: true, include_obfuscation: false}})) {
  for (const item of chunk.choices) {
    text += item.delta.content ?? '';
    if (item.finish_reason) finishes.push(item.finish_reason);
  }
  if (chunk.usage) used = chunk.usage;
}
assert.deepEqual(finishes, ['stop']);
assert.ok(used.completion_tokens > 0);
assert.deepEqual(JSON.parse(text), report);
const first = await api.chat.completions.messages.list(json.id, {limit: 2});
assert.equal(first.data.length, 2);
assert.equal(first.has_more, true);
const stored = first.data[1];
assert.equal(stored.role, 'assistant');
assert.equal(stored.content, 'Reviewed. Read access granted.');
assert.equal(stored.refusal, 'No writes.');
assert.deepEqual(stored.content_parts, parts.filter(p => p.type === 'text'));
assert.deepEqual(stored.original_content_parts, parts);
assert.equal(first.body.last_id, stored.id);
const next = await api.chat.completions.messages.list(json.id, {after: stored.id, limit: 10});
assert.equal(next.has_more, false);
assert.ok(next.data.some(m => m.role === 'tool' && m.tool_call_id === call.id &&
  JSON.parse(m.content).revision === revision));
const rejects = async (operation, status, param) => {
  await assert.rejects(operation, error => error.status === status &&
    (param === undefined || error.param === param));
};
await rejects(other.chat.completions.messages.list(json.id), 404);
await rejects(api.chat.completions.create({...options, messages: [{role: 'user', content: parts}]}),
  400, 'messages[0].content[1]');
await rejects(api.chat.completions.create({...options, messages: [{role: 'assistant', content:
  [parts[0], {type: 'refusal', refusal: false}]}]}), 400, 'messages[0].content[1].refusal');
assert.equal(wire.length, 8);
console.log(JSON.stringify({sdk: 'node-7.47.0', revision, call_id: call.id, stored_id: json.id,
  json_answer: JSON.parse(json.choices[0].message.content), sse_answer: JSON.parse(text),
  reads: [first.data.length, next.data.length], statuses: wire.map(x => x.status)}));

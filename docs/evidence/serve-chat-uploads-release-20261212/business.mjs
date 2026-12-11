import assert from 'node:assert/strict';
import { createHash } from 'node:crypto';
import { readFileSync, writeFileSync } from 'node:fs';
import { gzipSync } from 'node:zlib';
import { loadSdk } from '../../../tools/serve_protocol/sdk.mjs';

const cfg = JSON.parse(readFileSync(0, 'utf8'));
const { OpenAI } = loadSdk(cfg.sdk, cfg.version);
const digest = (value, algorithm = 'sha256') => createHash(algorithm).update(value).digest('hex');
const base = new URL(cfg.base);
assert.equal(base.protocol, cfg.managed_loopback ? 'http:' : 'https:');
assert.equal(base.hostname, '127.0.0.1');
const full = cfg.mode === 'full';
assert.ok(full || cfg.mode === 'light');
const wire = [];
function client(owner) {
  return new OpenAI({baseURL: cfg.base, apiKey: cfg.keys[owner], maxRetries: 0, timeout: 60000,
    fetch: async (input, init) => {
      const req = new Request(input, init);
      const url = new URL(req.url);
      assert.equal(url.origin, base.origin);
      assert.ok(wire.length < 15);
      const payload = Buffer.from(await req.clone().arrayBuffer());
      const result = await fetch(req, {redirect: 'error'});
      const body = Buffer.from(await result.clone().arrayBuffer());
      wire.push({method: req.method, path: url.pathname + url.search, owner, status: result.status,
        request_sha256: digest(payload), body_sha256: digest(body), media: result.headers.get('content-type'),
        json: (req.headers.get('content-type') ?? '').startsWith('application/json') ? JSON.parse(payload) : null,
        body: body.toString('utf8')});
      writeFileSync(cfg.out + '/http.json.gz', gzipSync(JSON.stringify(wire)));
      return result;
    }});
}
const api = client('alpha'), other = client('beta');
const source = readFileSync(cfg.source);
const expectedRevision = JSON.parse(source).publication.publication_revision;
assert.equal(expectedRevision, JSON.parse(readFileSync(cfg.policy, 'utf8')).state.policy.revision);
const upload = await api.uploads.create({filename: 'issued.json', bytes: source.length,
  purpose: 'assistants', mime_type: 'Application/JSON; charset=UTF-8; profile="Q4T;Release"'});
const cuts = full ? [source.subarray(0, 4096), source.subarray(4096)] : [source];
const part_ids = [];
for (const bytes of cuts) {
  const file = new File([bytes], 'part.bin', {type: 'application/octet-stream'});
  part_ids.push((await api.uploads.parts.create(upload.id, {data: file})).id);
}
const completion = {part_ids, md5: digest(source, 'md5')};
const completed = await api.uploads.complete(upload.id, completion);
assert.equal(completed.status, 'completed');
const id = completed.file.id;
if (full) assert.equal((await api.uploads.complete(upload.id, completion)).file.id, id);

const parts = [{type: 'text', text: 'Reviewed. '}, {type: 'refusal', refusal: 'No '},
  {type: 'text', text: 'Read access granted.'}, {type: 'refusal', refusal: 'writes.'}];
const history = [{role: 'user', content: 'Record the allowed operations in these project notes.'},
  {role: 'assistant', content: parts}, {role: 'user', content: 'Use read_release to read the registered project revision.'}];
const options = {model: cfg.model, max_completion_tokens: 96, temperature: 0, seed: 42, enable_thinking: false};
const tool = {name: 'read_release', description: 'Read the registered q4t project revision from its uploaded record.',
  parameters: {type: 'object', properties: {}, required: [], additionalProperties: false}};
let call = {id: 'call_uploaded_release', type: 'function', function: {name: 'read_release', arguments: '{}'}};
if (full) {
  const first = await api.chat.completions.create({...options, messages: history, tools: [{type: 'function', function: tool}],
    tool_choice: {type: 'function', function: {name: tool.name}}, parallel_tool_calls: false});
  const choice = first.choices[0];
  assert.equal(choice.finish_reason, 'tool_calls');
  assert.equal(choice.message.tool_calls.length, 1);
  call = choice.message.tool_calls[0];
  assert.equal(call.type, 'function');
  assert.equal(call.function.name, tool.name);
  assert.deepEqual(JSON.parse(call.function.arguments), {});
}
const downloaded = Buffer.from(await (await api.files.content(id)).arrayBuffer());
assert.deepEqual(downloaded, source);
const report = {revision: JSON.parse(downloaded).publication.publication_revision};
const messages = [...history, {role: 'assistant', content: null, tool_calls: [call]},
  {role: 'tool', tool_call_id: call.id, content: JSON.stringify(report)},
  {role: 'user', content: 'Return the revision from the tool result as a JSON object with the integer field revision.'}];
const response_format = {type: 'json_schema', json_schema: {name: 'registered_revision', strict: true,
  schema: {type: 'object', properties: {revision: {type: 'integer'}}, required: ['revision'], additionalProperties: false}}};
let jsonAnswer = null, storedId = null;
if (full) {
  const json = await api.chat.completions.create({...options, messages, response_format, store: true});
  assert.equal(json.choices[0].finish_reason, 'stop');
  jsonAnswer = JSON.parse(json.choices[0].message.content);
  assert.deepEqual(jsonAnswer, report);
  storedId = json.id;
}
let text = '', usage;
const stops = [];
for await (const chunk of await api.chat.completions.create({...options, messages, response_format, stream: true,
  stream_options: {include_usage: true, include_obfuscation: false}})) {
  for (const choice of chunk.choices) {
    text += choice.delta.content ?? '';
    if (choice.finish_reason) stops.push(choice.finish_reason);
  }
  if (chunk.usage) usage = chunk.usage;
}
assert.deepEqual(stops, ['stop']);
assert.ok(usage.completion_tokens > 0);
assert.deepEqual(JSON.parse(text), report);
if (full) {
  const page = await api.chat.completions.messages.list(storedId, {limit: 10});
  const row = page.data.find(x => x.role === 'assistant' && x.original_content_parts?.some(p => p.type === 'refusal'));
  assert.deepEqual(row.original_content_parts, parts);
  assert.equal(row.content, 'Reviewed. Read access granted.');
  assert.equal(row.refusal, 'No writes.');
  assert.ok(page.data.some(x => x.role === 'tool' && x.tool_call_id === call.id && JSON.parse(x.content).revision === expectedRevision));
  await assert.rejects(other.files.content(id), e => e.status === 404);
}
await api.files.delete(id);
writeFileSync(cfg.out + '/sdk.json', JSON.stringify({version: cfg.version, mode: cfg.mode, model_requests: full ? 3 : 1,
  requests: wire.length, statuses: wire.map(r => r.status), revision: expectedRevision, bytes: source.length,
  uploaded_sha256: digest(downloaded), upload_id: upload.id, file_id: id, call_id: call.id, stored_id: storedId,
  json_answer: jsonAnswer, stream_answer: JSON.parse(text), terminal: stops[0], usage}, null, 2) + '\n');

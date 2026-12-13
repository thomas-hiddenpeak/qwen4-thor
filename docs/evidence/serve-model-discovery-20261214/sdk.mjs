import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { gunzipSync } from 'node:zlib';
import { ChatClient, ProtocolError, validateCapabilities } from '../../../tools/examples/js/chat_client.mjs';
import { loadSdk } from '../../../tools/serve_protocol/sdk.mjs';

const [directory, version] = process.argv.slice(2);
const { OpenAI } = loadSdk(directory, version);
const wire = JSON.parse(gunzipSync(readFileSync(new URL('wire.json.gz', import.meta.url))));
const seen = [];
function reader(model, document, route, method = 'GET', expected) {
  let used = false;
  return new ChatClient(OpenAI, { model,
    protocolSha256: document.protocol_source_sha256, templateSha256: document.template.reference_sha256,
    fetchImpl: async (url, init) => {
      assert.equal(new URL(url).pathname, '/v1/' + route);
      assert.equal(init.method, method);
      assert.equal(used, false);
      used = true;
      if (expected) assert.deepEqual(JSON.parse(init.body), expected);
      seen.push(route);
      return new Response(raw, { headers: { 'content-type': route === 'chat/completions'
        ? 'text/event-stream' : 'application/json' } });
    } });
}
let raw;
for (const role of ['previous', 'candidate']) {
  raw = wire[role];
  const document = JSON.parse(raw);
  const name = role === 'previous' ? document.model : wire.alias.model;
  const caps = await reader(name, document, 'capabilities').capabilities();
  assert.deepEqual(caps, document);
  assert.equal(caps.template.message_profile, 'qwen3.8-openai-v4');
  assert.throws(() => validateCapabilities(caps, 'qwen3-asr-0.6b'), ProtocolError);
  if (role === 'previous') assert.throws(() => validateCapabilities(caps, wire.alias.model), ProtocolError);
}
const current = JSON.parse(wire.candidate);
raw = wire.catalog;
const { models } = await reader(wire.alias.model, current, 'models').models();
assert.deepEqual(models, JSON.parse(raw));
for (const task of [wire.migration, wire.alias]) {
  for (const [index, row] of task.exchanges.entries()) {
    const document = index === 0 && task === wire.migration ? JSON.parse(wire.previous) : current;
    raw = row.plan;
    const envelope = { request: row.request, include_prompt: false, include_token_ids: false };
    const preflight = reader(task.model, document, 'chat/preflight', 'POST', envelope);
    assert.deepEqual(await preflight.preflight(row.request), JSON.parse(raw));
    raw = row.stream;
    const response = await reader(task.model, document, 'chat/completions', 'POST', row.request).chat(row.request);
    assert.equal(response.model, task.model);
    if (index === 0) {
      const call = response.message.tool_calls[0];
      assert.equal(call.function.name, 'read_project_record');
      assert.equal(call.id, task.exchanges[1].request.messages.at(-1).tool_call_id);
    } else {
      assert.equal(response.message.content, task.final.answer);
    }
  }
}
assert.equal(seen.length, 11);
console.log(JSON.stringify({ sdk: 'node-' + version, routes: seen, models: models.data.length }));

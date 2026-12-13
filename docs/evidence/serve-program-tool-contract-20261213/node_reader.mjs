import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {resolve} from 'node:path';
import {pathToFileURL} from 'node:url';

const [sdkDir, compiled] = process.argv.slice(2);
const {default: OpenAI} = await import(pathToFileURL(resolve(sdkDir, 'index.mjs')));
const {event, inspect, resource} = await import(pathToFileURL(resolve(compiled)));
const {rows, patch} = JSON.parse(readFileSync(0, 'utf8'));
let eventCount = 0;
for (const row of rows) {
  const streaming = row.body?.stream === true;
  const expectedEvents = streaming ? row.wire.split(/\r?\n/).filter(s => s.startsWith('data: {'))
    .map(s => JSON.parse(s.slice(5))) : [];
  const original = streaming ? expectedEvents.at(-1).response : JSON.parse(row.wire);
  let requests = 0;
  const client = new OpenAI({apiKey: 'offline', baseURL: 'https://fixture.invalid/v1', maxRetries: 0,
    fetch: async (url, init) => {
      requests++;
      assert.equal(new URL(url).pathname, '/v1/responses' + (row.id ? '/' + row.id : ''));
      assert.equal(new URL(url).search, '');
      assert.equal(init.method, row.action === 'retrieve' ? 'GET' : 'POST');
      assert.deepEqual(init.body ? JSON.parse(init.body) : null, row.body);
      return new Response(row.wire, {headers: {'Content-Type': streaming ? 'text/event-stream' : 'application/json'}});
    }});
  const result = row.action === 'retrieve' ? await client.responses.retrieve(row.id) : await client.responses.create(row.body);
  let response = result;
  if (streaming) {
    const seen = [];
    for await (const value of result) {
      seen.push(value);
      const label = event(value);
      if (value.item?.caller) assert.equal(label, value.item.caller.caller_id);
      if (value.type === 'response.completed') response = value.response;
    }
    assert.deepEqual(seen, expectedEvents);
    eventCount += seen.length;
  }
  if (!Object.hasOwn(original, 'output_text') && Object.hasOwn(response, 'output_text')) {
    const {output_text, ...wireFields} = response;
    const text = original.output.filter(i => i.type === 'message').flatMap(i => i.content)
      .filter(part => part.type === 'output_text').map(part => part.text).join('');
    assert.equal(output_text, text);
    assert.deepEqual(wireFields, original);
  } else {
    assert.deepEqual(response, original);
  }
  const parsed = resource(response);
  const defs = original.tools.filter(t => t.type === 'namespace').flatMap(t => t.tools);
  assert.deepEqual(parsed.defs, defs.map(t => ({name: t.name, allowed: t.allowed_callers,
    output: t.type === 'function' ? t.output_schema : null})));
  assert.equal(parsed.explicitProgram, original.tool_choice?.type === 'programmatic_tool_calling');
  assert.deepEqual(parsed.refs, original.output.map(t => t.type === 'program' ? t.call_id : t.caller?.caller_id ?? null));
  assert.equal(requests, 1);
}
for (const item of patch) assert.equal(inspect(item), item.caller.caller_id);
const version = JSON.parse(readFileSync(resolve(sdkDir, 'package.json'), 'utf8')).version;
console.log(JSON.stringify({version, requests: rows.length, events: eventCount, patch_items: patch.length}));

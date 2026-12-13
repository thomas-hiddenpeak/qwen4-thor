import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {resolve} from 'node:path';
import {pathToFileURL} from 'node:url';

const [sdkDir, compiled] = process.argv.slice(2);
const {default: OpenAI} = await import(pathToFileURL(resolve(sdkDir, 'index.mjs')));
const typed = await import(pathToFileURL(resolve(compiled)));
const rows = JSON.parse(readFileSync(0, 'utf8'));
let requests = 0, frames = 0;

function flags(t) {
  if (t.type === 'namespace') return t.tools.map(c => ({
    async: c.async, deferred: c.defer_loading, callers: c.allowed_callers,
    schema: c.type === 'function' ? c.output_schema : undefined,
  }));
  if (t.type === 'function') return {async: t.async, deferred: t.defer_loading, schema: t.output_schema};
  if (t.type === 'custom') return {async: t.async, deferred: t.defer_loading};
  if (t.type === 'mcp') return {deferred: t.defer_loading};
  return null;
}
function item(i) {
  if (['function_call', 'custom_tool_call'].includes(i.type)) return i.async;
  if (i.type === 'tool_search_output') return i.tools.map(flags);
  if (i.type === 'tool_search_call') return [i.call_id, i.execution, i.arguments];
  return null;
}
function resource(r) { return [r.tools.map(flags), r.output.map(item)]; }

for (const row of rows) {
  const streaming = row.events.length > 0;
  const client = new OpenAI({apiKey: 'offline', baseURL: 'https://fixture.invalid/v1', maxRetries: 0,
    fetch: async (url, init) => {
      assert.equal(String(url), 'https://fixture.invalid/v1/responses' + (row.id ? '/' + row.id : ''));
      assert.equal(init.method, row.action === 'retrieve' ? 'GET' : 'POST');
      assert.deepEqual(init.body ? JSON.parse(init.body) : null, row.body);
      requests++;
      return new Response(row.wire, {headers: {'Content-Type': streaming ? 'text/event-stream' : 'application/json'}});
    }});
  const result = row.id ? await client.responses.retrieve(row.id) : await client.responses.create(row.body);
  if (streaming) {
    const seen = [];
    for await (const event of result) {
      const raw = row.events[seen.length];
      assert.deepEqual(typed.event(event), raw.item ? item(raw.item) : raw.response ? resource(raw.response) : null);
      seen.push(event);
    }
    assert.deepEqual(seen, row.events);
    frames += seen.length;
  } else {
    assert.deepEqual(typed.resource(result), resource(row.original));
    if (Object.hasOwn(result, 'output_text') && !Object.hasOwn(row.original, 'output_text')) {
      const {output_text, ...wire} = result;
      assert.equal(output_text, row.original.output.filter(i => i.type === 'message')
        .flatMap(i => i.content).filter(c => c.type === 'output_text').map(c => c.text).join(''));
      assert.deepEqual(wire, row.original);
    } else assert.deepEqual(result, row.original);
  }
}
assert.equal(requests, rows.length);
console.log(JSON.stringify({requests, events: frames}));

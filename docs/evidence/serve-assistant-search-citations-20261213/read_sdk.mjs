import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {resolve} from 'node:path';
import {pathToFileURL} from 'node:url';

const [sdk, output] = process.argv.slice(2);
const {default: OpenAI} = await import(pathToFileURL(resolve(sdk, 'index.mjs')));
const message = JSON.parse(readFileSync(resolve(output, 'assistant-search-message.json')));
const wire = readFileSync(resolve(output, 'assistant-search.sse'), 'utf8');
const body = wire.slice(wire.indexOf('\r\n\r\n') + 4);
const root = '/v1/threads/' + message.thread_id;
const routes = [];
const fetch = async (input, init) => {
  const url = new URL(input.url ?? input);
  const method = init?.method ?? input.method;
  routes.push([method, url.pathname]);
  if (method === 'POST' && url.pathname === root + '/runs') {
    assert.equal(JSON.parse(init.body).stream, true);
    return new Response(body, {headers: {'content-type': 'text/event-stream'}});
  }
  assert.equal(method, 'GET');
  assert.equal(url.pathname, root + '/messages/' + message.id);
  return Response.json(message);
};
const client = new OpenAI({apiKey: 'offline', baseURL: 'https://fixture.invalid/v1', maxRetries: 0, fetch});
const stream = client.beta.threads.runs.stream(message.thread_id, {assistant_id: message.assistant_id});
const version = JSON.parse(readFileSync(resolve(sdk, 'package.json'))).version;
const events = [];
const deltas = [];
const searchDeltas = [];
const callbacks = [];
stream.on('toolCallCreated', call => callbacks.push(['created', call.type, call.id]));
stream.on('toolCallDone', call => callbacks.push(['done', call.type, call.id]));
let completed;
let completedToolSteps = 0;
stream.on('event', event => {
  events.push(event.event);
  if (event.event === 'thread.message.completed') completed = structuredClone(event.data);
  if (event.event === 'thread.run.step.completed' && event.data.step_details.type === 'tool_calls') {
    assert.equal(event.data.step_details.tool_calls[0].id, searchDeltas[0]);
    completedToolSteps++;
  }
  if (event.event === 'thread.run.step.delta') {
    for (const call of event.data.delta.step_details.tool_calls) {
      assert.equal(call.type, 'file_search');
      assert.equal(call.index, 0);
      assert.deepEqual(call.file_search, {});
      searchDeltas.push(call.id);
    }
  }
  if (event.event !== 'thread.message.delta') return;
  for (const part of event.data.delta.content ?? [])
    deltas.push(...structuredClone(part.text?.annotations ?? []));
});
const [final] = await stream.finalMessages();
const saved = await client.beta.threads.messages.retrieve(message.id, {thread_id: message.thread_id});
assert.equal(searchDeltas.length, 1);
assert.equal(completedToolSteps, 1);
const [search] = searchDeltas;
assert.deepEqual(callbacks, [['created', 'file_search', search], ['done', 'file_search', search]]);
assert.equal(routes.length, 2);
assert.equal(events.at(-1), 'thread.run.completed');
assert.equal(final.id, saved.id);
assert.deepEqual(completed, saved);
const snapshot = structuredClone(saved.content[0].text);
// 6.34 keeps the array-position field from the delta in its accumulated object.
const snapshotHasIndex = version === '6.34.0';
if (snapshotHasIndex) snapshot.annotations[0].index = 0;
assert.deepEqual(final.content[0].text, snapshot);
const text = saved.content[0].text;
const [ref] = text.annotations;
assert.equal(text.annotations.length, 1);
assert.equal(ref.text, '[file:' + ref.file_citation.file_id + ']');
assert.equal(Array.from(text.value).slice(ref.start_index, ref.end_index).join(''), ref.text);
assert.deepEqual(deltas, [{...ref, index: 0}]);
console.log(JSON.stringify({version, snapshot_has_delta_index: snapshotHasIndex,
  frames: events.length, file: ref.file_citation.file_id, start: ref.start_index,
  end: ref.end_index, annotation_deltas: deltas.length, search, completed_tool_steps: completedToolSteps, tool_callbacks: callbacks.map(c => c[0])}));

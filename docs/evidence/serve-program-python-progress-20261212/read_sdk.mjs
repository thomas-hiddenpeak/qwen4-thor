import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { pathToFileURL } from 'node:url';
import { gunzipSync } from 'node:zlib';
import { ResponseStreamCursor, readResponseTerminal } from '../../../tools/serve_responses/stream_client.mjs';

const [packagePath, capture] = process.argv.slice(2);
const { default: OpenAI } = await import(pathToFileURL(resolve(packagePath, 'index.mjs')));
const wire = JSON.parse(gunzipSync(readFileSync(capture)));
const rid = JSON.parse(wire.original).id;
const live = wire.live.split(/\r?\n/).filter(line => line.startsWith('data: ')).map(line => JSON.parse(line.slice(6)));
const cursor = live.find(e => e.type.endsWith('.interpreting')).sequence_number - 1;
const fetch = async (input, init) => {
  const url = new URL(input.url ?? input);
  const method = init?.method ?? input.method ?? 'GET';
  let name;
  if (method === 'POST' && url.pathname === '/v1/responses/' + rid + '/cancel') {
    name = 'cancel';
  } else {
    assert.equal(method, 'GET');
    assert.equal(url.pathname, '/v1/responses/' + rid);
    if (url.searchParams.get('stream') === 'true') {
      assert.equal(url.searchParams.get('starting_after'), String(cursor));
      name = 'replay';
    } else {
      name = url.searchParams.has('include[]') ? 'running' : 'original';
    }
  }
  return new Response(wire[name], { headers: { 'content-type': name === 'replay' ? 'text/event-stream' : 'application/json' } });
};
const sdk = new OpenAI({ apiKey: 'fixture', baseURL: 'https://fixture.invalid/v1', maxRetries: 0, fetch });
function child(resource, status) {
  const items = resource.output.filter(item => item.type === 'code_interpreter_call');
  assert.equal(items.length, 1);
  assert.equal(items[0].status, status);
  assert.equal(items[0].outputs, null);
  return items[0].id;
}
const running = await sdk.responses.retrieve(rid, { include: ['code_interpreter_call.outputs'] });
assert.equal(running.status, 'in_progress');
const item = child(running, 'interpreting');
const cancelled = await sdk.responses.cancel(rid);
assert.equal(cancelled.status, 'cancelled');
assert.equal(child(cancelled, 'incomplete'), item);
const tail = [];
for await (const event of await sdk.responses.retrieve(rid, { stream: true, starting_after: cursor })) {
  tail.push(event);
}
assert.deepEqual(tail.map(e => [e.sequence_number, e.type]), live.slice(cursor + 1).map(e => [e.sequence_number, e.type]));
const position = new ResponseStreamCursor(rid, cursor);
const terminal = await readResponseTerminal(tail, { cursor: position, retrieveStored: id => sdk.responses.retrieve(id) });
assert.equal(terminal.status, 'cancelled');
assert.equal(terminal.id, rid);
assert.equal(child(terminal, 'incomplete'), item);
assert.equal(position.sequence_number, live.at(-1).sequence_number);
const version = JSON.parse(readFileSync(resolve(packagePath, 'package.json'))).version;
console.log(JSON.stringify({ version, response: rid, child: item, cursor, replay_frames: tail.length }));

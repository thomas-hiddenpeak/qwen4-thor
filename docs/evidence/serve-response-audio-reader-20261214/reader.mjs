import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { pathToFileURL } from 'node:url';

const { readResponseTerminal, readResponseResource, ResponseStreamCursor, ResponseStreamProtocolError } =
  await import(pathToFileURL(resolve(process.argv[2], 'stream_client.mjs')));
const { request, rows } = JSON.parse(readFileSync(0, 'utf8'));
const verdicts = {};
for (const [name, { resource, events, valid, lookup, start }] of Object.entries(rows)) {
  const cursor = new ResponseStreamCursor(resource.id, start);
  let calls = 0;
  function retrieveStored(id) { assert.equal(id, resource.id); calls++; return resource; }
  try {
    const result = events.length || !readResponseResource
      ? await readResponseTerminal(events, { cursor, request, retrieveStored })
      : readResponseResource(resource, { request });
    assert.equal(result, lookup || !events.length ? resource : events.at(-1).response);
    verdicts[name] = true;
  } catch (error) {
    assert.ok(error instanceof ResponseStreamProtocolError, name + ': ' + error);
    assert.equal(error.response_id, resource.id);
    verdicts[name] = false;
  }
  if (process.argv[3] !== 'after') continue;
  assert.equal(verdicts[name], valid, name);
  if (!lookup) assert.equal(calls, 0);
  if (lookup && valid) assert.equal(calls, 1);
  if (events.length && !valid) assert.equal(cursor.sequence_number, start ?? 7, name);
  if (events.length && valid && !lookup) assert.equal(cursor.sequence_number, 23);
}
if (process.argv[3] === 'after') {
  const events = rows.full.events;
  const item = events.at(-1).response;
  for (let index = 0; index < events.length; index++) {
    const cursor = new ResponseStreamCursor(item.id);
    async function* interrupted() {
      yield* events.slice(0, index);
      throw new Error('interrupted');
    }
    await assert.rejects(readResponseTerminal(interrupted(), { request, cursor }), /interrupted/);
    assert.equal(cursor.sequence_number, index ? Math.min(7, index - 1) : null);
    const start = cursor.sequence_number === null ? 0 : cursor.sequence_number + 1;
    const saved = new ResponseStreamCursor(cursor.response_id, cursor.sequence_number, cursor.saw_output);
    assert.equal(await readResponseTerminal(events.slice(start), { request, cursor: saved }), item);
    assert.equal(saved.sequence_number, 23);
    const calls = [];
    assert.equal(await readResponseTerminal(events.slice(0, index), { request, responseId: item.id,
      retrieveStored(id) { calls.push(id); return item; } }), item);
    assert.deepEqual(calls, [item.id]);
  }
}
console.log(JSON.stringify(verdicts));

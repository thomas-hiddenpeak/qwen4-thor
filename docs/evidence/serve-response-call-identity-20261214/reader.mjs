import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { pathToFileURL } from 'node:url';

const { readResponseTerminal, readResponseResource, ResponseStreamCursor, ResponseStreamProtocolError } =
  await import(pathToFileURL(resolve(process.argv[2], 'stream_client.mjs')));
const rows = JSON.parse(readFileSync(0, 'utf8'));
const verdicts = {};
for (const [name, { resource, events, valid, lookup, start, request }] of Object.entries(rows)) {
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
  if (events.length && !valid) assert.ok(cursor.sequence_number < events.at(-1).sequence_number, name);
  if (events.length && valid && !lookup) assert.equal(cursor.sequence_number, events.at(-1).sequence_number);
  if (!rows[name].wire) continue;
  for (let index = 0; index < events.length; index++) {
    const interruptedCursor = new ResponseStreamCursor(resource.id);
    async function* interrupted() {
      yield* events.slice(0, index);
      throw new Error('interrupted');
    }
    await assert.rejects(readResponseTerminal(interrupted(), { cursor: interruptedCursor, request }), /interrupted/);
    const sequence = interruptedCursor.sequence_number;
    const saved = new ResponseStreamCursor(resource.id, sequence, interruptedCursor.saw_output);
    const resumed = events.slice(sequence === null ? 0 : sequence + 1);
    assert.equal(await readResponseTerminal(resumed, { cursor: saved, request }), events.at(-1).response);
    assert.equal(saved.sequence_number, events.length - 1);
    const prior = new ResponseStreamCursor(resource.id, index ? index - 1 : null);
    assert.equal(await readResponseTerminal(events.slice(index), { cursor: prior, request }), events.at(-1).response);
    const visits = [];
    const found = await readResponseTerminal(events.slice(0, index), { request, responseId: resource.id,
      retrieveStored(id) { visits.push(id); return resource; } });
    assert.equal(found, resource);
    assert.deepEqual(visits, [resource.id]);
  }
}
console.log(JSON.stringify(verdicts));

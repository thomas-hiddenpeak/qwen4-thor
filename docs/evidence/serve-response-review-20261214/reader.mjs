import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { pathToFileURL } from 'node:url';

const [root, mode] = process.argv.slice(2);
const { readResponseTerminal, readResponseResource, ResponseStreamCursor,
  ResponseStreamProtocolError } = await import(pathToFileURL(resolve(root, 'stream_client.mjs')));
const current = mode === 'current';
const results = {};
for (const [name, { resource, events, request, valid }] of Object.entries(JSON.parse(readFileSync(0, 'utf8')))) {
  const cursor = new ResponseStreamCursor(resource.id);
  let calls = 0;
  function retrieveStored(id) {
    assert.equal(id, resource.id);
    calls++;
    return resource;
  }
  try {
    const result = await readResponseTerminal(events, { cursor, retrieveStored, request });
    assert.equal(result, events.length ? events.at(-1).response : resource);
    results[name] = true;
  } catch (error) {
    assert.ok(error instanceof ResponseStreamProtocolError, String(error));
    assert.equal(error.response_id, resource.id);
    results[name] = false;
  }
  assert.equal(calls, events.length ? 0 : 1);
  if (!current) continue;
  assert.equal(results[name], valid, name);
  assert.equal(cursor.sequence_number, events.length ? events.length - (valid ? 1 : 2) : null, name);
  if (['filtered-prefix', 'output_block'].includes(name)) {
    const prefix = new ResponseStreamCursor();
    await assert.rejects(readResponseTerminal(events.slice(0, -1), { cursor: prefix, request }),
      ResponseStreamProtocolError);
    assert.equal(prefix.saw_output, name === 'filtered-prefix');
    for (const lookup of [true, false]) {
      const saved = new ResponseStreamCursor(prefix.response_id, prefix.sequence_number, prefix.saw_output);
      const resumed = readResponseTerminal(lookup ? [] : events.slice(-1), {
        cursor: saved, request, retrieveStored: lookup ? retrieveStored : undefined });
      if (prefix.saw_output) {
        await assert.rejects(resumed, ResponseStreamProtocolError);
        assert.equal(saved.sequence_number, prefix.sequence_number);
      } else {
        assert.equal(await resumed, lookup ? resource : events.at(-1).response);
      }
    }
    assert.equal(calls, 1);
  }
  if (name === 'filtered-prefix') continue;
  if (valid) assert.equal(readResponseResource(resource, { request }), resource);
  else assert.throws(() => readResponseResource(resource, { request }), ResponseStreamProtocolError, name);
}
console.log(JSON.stringify(results));

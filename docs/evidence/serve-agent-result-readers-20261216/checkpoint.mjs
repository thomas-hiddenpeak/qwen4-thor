import assert from 'node:assert/strict';
import { readFileSync, writeFileSync } from 'node:fs';
import { pathToFileURL } from 'node:url';
import { resolve } from 'node:path';

const [dir, file, operation] = process.argv.slice(2);
const reader = await import(pathToFileURL(resolve(dir, 'stream_client.mjs')));
const row = JSON.parse(readFileSync(0, 'utf8'));
const args = { request: row.request, responseId: row.response.id, retrievalInclude: row.get };
const auth = { scope: 'fixture', key: Uint8Array.from({ length: 32 }, (_, i) => i) };
if (operation === 'save') {
  const cursor = new reader.ResponseStreamCursor();
  await assert.rejects(reader.readResponseTerminal(row.events.slice(0, 2), { ...args, cursor }), /before a terminal/);
  assert.equal(cursor.sequence_number, 1);
  assert.equal(cursor.terminal, false);
  writeFileSync(file, cursor.checkpoint(auth), { flag: 'wx', mode: 0o600 });
} else {
  const token = readFileSync(file, 'utf8');
  const cursor = reader.ResponseStreamCursor.fromCheckpoint(token, { ...auth, responseId: row.response.id });
  assert.equal(cursor.sequence_number, 1);
  assert.equal(cursor.terminal, false);
  try {
    const result = await reader.readResponseTerminal(row.events.slice(2), { ...args, cursor });
    assert.equal(result.id, row.response.id);
    assert.equal(cursor.terminal, true);
    console.log('resumed');
  } catch (error) {
    assert.ok(error instanceof reader.ResponseStreamProtocolError);
    assert.match(error.message, /Request tool settings changed/);
    assert.equal(cursor.sequence_number, 1);
    assert.equal(cursor.terminal, false);
    assert.equal(cursor.checkpoint(auth), token);
    const stored = reader.readResponseResource(row.response, args);
    assert.equal(stored.id, row.response.id);
    assert.deepEqual(stored.output, row.response.output);
    console.log('held-and-read-stored');
  }
}

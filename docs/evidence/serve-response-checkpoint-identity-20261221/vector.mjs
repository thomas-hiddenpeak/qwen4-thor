import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { pathToFileURL } from 'node:url';
import assert from 'node:assert/strict';

const reader = await import(pathToFileURL(resolve(process.argv[2],'tools/serve_responses/stream_client.mjs')));
const auth = { key: Uint8Array.from({length:32}, (_, i) => i), scope:'project/docs' };
const { vectors, saved } = JSON.parse(readFileSync(0,'utf8'));
const out = {};
for (const [label,item] of Object.entries(vectors)) {
  let cursor;
  if (saved) {
    cursor = reader.ResponseStreamCursor.fromCheckpoint(saved[label], { ...auth, responseId:item.rid });
  } else {
    cursor = new reader.ResponseStreamCursor(item.rid);
    await assert.rejects(reader.readResponseTerminal(item.prefix, {cursor,request:item.body}), /before a terminal/);
  }
  const value = cursor.checkpoint(auth);
  assert.equal(cursor.sequence_number, item.prefix.length-1);
  assert.equal(cursor.terminal, false);
  assert.ok(value.length <= 512 && !value.includes('private_name') && !value.includes('pmpt_docs'));
  assert.ok(!/resp_origin|conv_source|private_model/.test(value));
  if (saved) assert.equal(value, saved[label]);
  out[label] = value;
}
console.log(JSON.stringify(out));

import assert from 'node:assert/strict';
import { createHash } from 'node:crypto';
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { pathToFileURL } from 'node:url';

const r = await import(pathToFileURL(resolve(process.argv[2], 'tools/serve_responses/stream_client.mjs')));
const auth = {key:Uint8Array.from({length:32}, (_,i) => i), scope:'test/file'};
const results = {};
function parse(input) {
  return JSON.parse(input, (key, value, context) =>
    typeof value === 'number' && String(value) !== context.source ? JSON.rawJSON(context.source) : value);
}

for (const [key,line] of Object.entries(JSON.parse(readFileSync(0,'utf8')))) {
  const {request,event,toolHistory} = parse(line);
  const cursor = new r.ResponseStreamCursor();
  await assert.rejects(r.readResponseTerminal([event], {cursor,request,toolHistory}), /before a terminal/);
  const token = cursor.checkpoint(auth);
  const restored = r.ResponseStreamCursor.fromCheckpoint(token, {...auth,responseId:'resp_test'});
  const changed = key.endsWith('/prior') ? line.replace('0.7','0.8') :
    line.replace(key.split('/').length === 4 ? key.split('/').at(-1) : '0.70000000000000001', '0.70000000000000002');
  for (const input of [line,changed]) {
    await assert.rejects(r.readResponseTerminal([], {
      request,cursor:restored,toolHistory:parse(input).toolHistory,
    }), input === line ? /before a terminal/ : /changed on resume/);
    assert.equal(restored.sequence_number,0);
    assert.equal(restored.terminal,false);
    assert.equal(restored.checkpoint(auth),token);
  }
  results[key] = createHash('sha256').update(token).digest('hex');
}
console.log(JSON.stringify(results));

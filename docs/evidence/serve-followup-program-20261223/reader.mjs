import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {resolve} from 'node:path';
import {pathToFileURL} from 'node:url';

const src = resolve(process.argv[2], 'tools/serve_responses/stream_client.mjs');
const api = await import(pathToFileURL(src));
for (const [reply,request,toolHistory,change] of JSON.parse(readFileSync(0, 'utf8'))) {
  const read = () => api.responseClientCalls(reply,{request,responseId:reply.id,toolHistory});
  if (change === 'ok') assert.deepEqual(read().map(call => call.name),['read_release']);
  else assert.throws(read, error => error instanceof api.ResponseStreamProtocolError &&
    error.message === (change === 'arguments' ? 'Function arguments differ from declaration'
      : 'Missing original program declaration'));
}
console.log('Node verified 12 direct reads');

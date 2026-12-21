import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { pathToFileURL } from 'node:url';

const { ResponseStreamCursor, ResponseStreamProtocolError, responseClientCalls, readResponseTerminal } =
  await import(pathToFileURL(resolve(process.argv[2], 'tools/serve_responses/stream_client.mjs')));
const records = {};
for (const { name, answer, events, request, spent, review } of JSON.parse(readFileSync(0, 'utf8'))) {
  if (review) {
    const params = request.tools.at(-1).parameters;
    if (name.startsWith('shared-')) params.properties.right = params.properties.left;
    if (name.startsWith('annotation-')) params.default = params.$defs.X;
    if (name.startsWith('omit-')) params.description = undefined;
  }
  const initial = JSON.stringify(request);
  const outcomes = [];
  for (const mode of review ? ['json', 'resume'] : spent == null ? ['json', 'stream', 'resume'] : ['resume']) {
    const cursor = new ResponseStreamCursor('resp_docs', mode === 'resume' ? 5 : null);
    let result;
    try {
      const resource = mode === 'json' ? answer : await readResponseTerminal(
        mode === 'resume' ? events.slice(-1) : events, { cursor, request });
      assert.deepEqual(responseClientCalls(resource, { request }), answer.output.filter(x => x.type === 'function_call'));
      result = 'delivered';
    } catch (exc) {
      assert.ok(exc instanceof ResponseStreamProtocolError, name + ' ' + exc);
      assert.equal(exc.response_id, 'resp_docs');
      result = exc.message;
    }
    outcomes.push([result, cursor.terminal, cursor.sequence_number]);
    assert.equal(JSON.stringify(request), initial);
  }
  records[name] = outcomes;
}
console.log(JSON.stringify(records));

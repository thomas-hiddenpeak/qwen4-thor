import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {resolve} from 'node:path';
import {pathToFileURL} from 'node:url';
const [dir,side] = process.argv.slice(2);
const {responseToolOutputs,verifiedResponseToolSubmission,ResponseStreamProtocolError} =
  await import(pathToFileURL(resolve(dir,'tools/serve_responses/stream_client.mjs')));
const {source,appends:[batch],body} = JSON.parse(readFileSync(0,'utf8'));
const parent = source.resource, values = new Map(Object.entries(batch.results));
const original = {request:source.request,responseId:parent.id,toolHistory:source.history};
const append = {...original,conversationId:batch.conversation};
const submissionTargets = {...batch.targets,resolved_items:batch.receipt.data};
const result = [];
for (const call of [() => responseToolOutputs(parent,values,append),
  () => verifiedResponseToolSubmission(parent,values,batch.submitted,{...append,submissionTargets})]) {
  assert.throws(call, error => error instanceof ResponseStreamProtocolError &&
    error.message === 'Missing synchronous tool result');
  result.push('Missing synchronous tool result');
}
if (side === 'new') {
  const partial = {...append,partialAppend:true};
  assert.deepEqual(responseToolOutputs(parent,values,partial),batch.submitted.items);
  assert.deepEqual(verifiedResponseToolSubmission(parent,values,batch.submitted,
    {...partial,submissionTargets}),batch.submitted);
  result.push('partial','receipt');
}
assert.deepEqual(responseToolOutputs(parent,new Map(Object.entries(source.results)),
  {...original,confirmedCallIds:submissionTargets.call_ids}),body.input);
result.push('complete');
console.log(JSON.stringify(result));

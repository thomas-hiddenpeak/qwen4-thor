import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {resolve} from 'node:path';
import {pathToFileURL} from 'node:url';
const {readResponseResource, ResponseStreamProtocolError} = await import(
  pathToFileURL(resolve(process.argv[2],'tools/serve_responses/stream_client.mjs')));
const {body:request,reply,rid,before} = JSON.parse(readFileSync(0,'utf8'));
assert.equal(Object.hasOwn(request.input[1],'call_id'),false);
try {
  const checked = readResponseResource(reply,{request,responseId:rid,toolHistory:{inherited:before}});
  assert.equal(checked.id,rid);
  assert.equal(Object.hasOwn(request.input[1],'call_id'),false);
  console.log('read');
} catch (error) {
  assert.ok(error instanceof ResponseStreamProtocolError);
  assert.equal(error.message,'Invalid program child ID');
  console.log('missing id');
}

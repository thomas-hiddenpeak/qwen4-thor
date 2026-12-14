// Use only the installed SDK and recorded replies with an in-memory fetch.
import assert from 'node:assert/strict';
import { createHash } from 'node:crypto';
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { pathToFileURL } from 'node:url';
import { loadSdk } from '../../../tools/serve_protocol/sdk.mjs';

const [moduleFile, directory, version] = process.argv.slice(2);
const {OpenAI} = loadSdk(directory, version);
const {ChatClient, ProtocolError, prepareToolCalls} = await import(pathToFileURL(resolve(moduleFile)));
const [rows, tests] = JSON.parse(readFileSync(0));
const outcomes = {};
for (const [name, test] of Object.entries(tests)) {
  const row = rows[test.wire];
  const raw = Buffer.from(row.response,'base64');
  let submits = 0;
  const api = new ChatClient(OpenAI, {fetchImpl:async (url, init) => {
    ++submits;
    assert.deepEqual(JSON.parse(init.body), test.request);
    return new Response(raw,{status:row.status, headers:{'content-type':row.media}});
  }});
  try {
    const reply = await api.chat(test.request);
    assert.ok(reply.raw.equals(raw));
    outcomes[name] = ['tool_calls','function_call'].includes(reply.finish_reason)
      ? prepareToolCalls(reply,{read_project_record() {}}).map(c => c.call_id) : reply.finish_reason;
  } catch (error) {
    assert.ok(error instanceof ProtocolError && error.capture[0].raw.equals(raw));
    assert.equal(error.capture[0].automatic_retry,false);
    outcomes[name] = 'rejected';
  }
  assert.equal(submits,1);
}
console.log(JSON.stringify({reader:createHash('sha256').update(readFileSync(moduleFile)).digest('hex'),
  version, outcomes},null,2));

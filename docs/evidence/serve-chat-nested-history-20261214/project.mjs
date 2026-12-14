// The history builder is independent of the installed OpenAI SDK.
import {createHash} from 'node:crypto';
import {readFileSync} from 'node:fs';
import {pathToFileURL} from 'node:url';
import assert from 'node:assert/strict';

const path = process.argv[2];
const {makeRequest} = await import(pathToFileURL(path));
const rows = JSON.parse(readFileSync(0));
const projection = {};
for (const [key, messages] of Object.entries(rows)) {
  const before = structuredClone(messages);
  projection[key] = makeRequest(messages).messages;
  assert.deepEqual(messages, before);
}
const reader = createHash('sha256').update(readFileSync(path)).digest('hex');
console.log(JSON.stringify({projection, reader}));

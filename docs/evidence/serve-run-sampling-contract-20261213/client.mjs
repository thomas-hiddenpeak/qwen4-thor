import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {resolve} from 'node:path';
import {pathToFileURL} from 'node:url';

const [sdk, baseURL] = process.argv.slice(2);
const {default: OpenAI} = await import(pathToFileURL(resolve(sdk, 'index.mjs')));
const client = new OpenAI({apiKey: 'fixture', baseURL, timeout: 5000, maxRetries: 0});
const runs = client.beta.threads.runs;
for (const row of JSON.parse(readFileSync(0, 'utf8'))) {
  const [, , , thread, , id] = row.path.split('/');
  let result;
  try {
    switch (row.operation) {
      case 'thread': result = await client.beta.threads.create(); break;
      case 'existing': result = await runs.create(thread, row.request); break;
      case 'combined': result = await client.beta.threads.createAndRun(row.request); break;
      case 'submit': result = await runs.submitToolOutputs(id, {thread_id: thread, ...row.request}); break;
      case 'retrieve': result = await runs.retrieve(id, {thread_id: thread}); break;
      default: throw new Error(row.operation);
    }
  } catch (error) {
    assert.equal(row.status, 400);
    assert(error instanceof OpenAI.BadRequestError);
    assert.equal(error.param, row.reply.error.param);
    continue;
  }
  assert.equal(row.status, 200);
  const keys = row.operation === 'thread' ? ['id', 'object', 'metadata', 'tool_resources'] :
    ['id', 'thread_id', 'assistant_id', 'status', 'temperature', 'top_p'];
  for (const key of keys) assert.deepEqual(result[key], row.reply[key]);
}

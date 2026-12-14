import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {resolve} from 'node:path';
import {pathToFileURL} from 'node:url';
import {readAssistantMessages} from '../../../tools/serve_responses/stream_client.mjs';

const root = resolve(process.argv[2]);
const {default: OpenAI} = await import(pathToFileURL(resolve(root, 'index.mjs')));
const version = JSON.parse(readFileSync(resolve(root, 'package.json'))).version;
const cases = {};
for (const [name, row] of Object.entries(JSON.parse(readFileSync(0, 'utf8')))) {
  let requests = 0;
  const fetch = async (input, init) => {
    const req = new Request(input, init);
    assert.equal(req.method, 'POST');
    assert.equal(new URL(req.url).pathname, row.path);
    assert.deepEqual(await req.json(), row.request);
    requests++;
    return new Response(row.sse, {headers: {'content-type': 'text/event-stream'}});
  };
  const client = new OpenAI({apiKey: 'fixture', baseURL: 'https://replay.invalid/v1', fetch, maxRetries: 0});
  const {stream: _, ...args} = row.request;
  const threads = client.beta.threads;
  let stream;
  if (row.operation === 'create') stream = threads.createAndRunStream(args);
  else if (row.operation === 'submit') {
    stream = threads.runs.submitToolOutputsStream(row.run.id, {thread_id: row.run.thread_id, ...args});
  } else stream = threads.runs.stream(row.run.thread_id, args);

  const {thread_id: threadId, run_id: runId, assistant_id: assistantId, tool_outputs: toolOutputs} = row.options;
  const options = {threadId, runId, assistantId, toolOutputs};
  let count;
  if (row.reject) {
    await assert.rejects(readAssistantMessages(stream, options), /Assistant/);
    count = 'rejected';
  } else if (row.missing_terminal) {
    await assert.rejects(readAssistantMessages(stream, options), /before the final Assistant message/);
    count = 'missing_terminal';
  } else {
    const messages = await readAssistantMessages(stream, options);
    assert.deepEqual(messages, row.messages, name);
    assert.deepEqual(await stream.finalRun(), row.run, name);
    assert.deepEqual((await stream.finalRunSteps()).map(step => step.id), row.steps, name);
    count = messages.length;
  }
  assert.equal(requests, 1);
  cases[name] = {messages: count, status: row.run.status, requests};
}
console.log(JSON.stringify({version, cases}));

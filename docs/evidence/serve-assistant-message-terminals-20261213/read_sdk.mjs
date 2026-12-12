import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {resolve} from 'node:path';
import {pathToFileURL} from 'node:url';
import {gunzipSync} from 'node:zlib';

const [sdk, fixture] = process.argv.slice(2);
const {default: OpenAI} = await import(pathToFileURL(resolve(sdk, 'index.mjs')));
const version = JSON.parse(readFileSync(resolve(sdk, 'package.json'))).version;
const rows = JSON.parse(gunzipSync(readFileSync(fixture)));
const cases = {};
for (const [name, {sse, message, run, step}] of Object.entries(rows)) {
  const callbacks = [], events = [], requests = [];
  const fetch = async (input, init) => {
    const method = init?.method ?? input.method;
    const path = new URL(input.url ?? input).pathname;
    requests.push([method, path]);
    if (method === 'POST') {
      assert.equal(path, '/v1/threads/runs');
      assert.equal(JSON.parse(init.body).stream, true);
      return new Response(sse, {headers: {'content-type': 'text/event-stream'}});
    }
    assert.equal(path, '/v1/threads/' + run.thread_id + '/messages/' + message.id);
    return Response.json(message);
  };
  const client = new OpenAI({apiKey: 'fixture', baseURL: 'https://fixture.invalid/v1', maxRetries: 0, fetch});
  const stream = client.beta.threads.createAndRunStream({assistant_id: run.assistant_id});
  stream.on('messageDone', data => callbacks.push(structuredClone(data)));
  const failedSteps = [];
  stream.on('event', event => {
    events.push(event.event);
    if (event.event === 'thread.run.step.failed') failedSteps.push(structuredClone(event.data));
    if (['thread.run.step.created', 'thread.run.step.in_progress'].includes(event.event)) {
      assert.equal(event.data.last_error, null);
    }
  });
  const final = await stream.finalRun();
  const messages = await stream.finalMessages();
  assert.deepEqual(final, run);
  assert.equal(events.at(-1), 'thread.run.' + run.status);
  assert.deepEqual(callbacks, message ? [message] : []);
  if (message) {
    const stored = await client.beta.threads.messages.retrieve(message.id, {thread_id: run.thread_id});
    assert.deepEqual(stored, message);
    assert.equal(messages.length, 1);
    assert.equal(messages[0].id, message.id);
    assert.equal(messages[0].status, version === '6.34.0' ? 'in_progress' : message.status);
  } else {
    assert.deepEqual(messages, []);
  }
  assert.equal(requests.length, message ? 2 : 1);
  cases[name] = {frames: events.length, done: callbacks.length, snapshot: messages[0]?.status ?? null};
  if (step) {
    assert.deepEqual(failedSteps, [step]);
    cases[name].step_code = failedSteps[0].last_error.code;
  }
}
console.log(JSON.stringify({version, cases}));

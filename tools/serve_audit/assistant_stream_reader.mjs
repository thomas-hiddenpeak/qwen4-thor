// Consume the three named Assistants stream helpers of the selected Node SDK.
import assert from 'node:assert/strict';
import {mkdirSync, readFileSync, writeFileSync} from 'node:fs';
import {resolve} from 'node:path';
import {pathToFileURL} from 'node:url';
import {readAssistantMessages} from '../serve_responses/stream_client.mjs';

const cfg = JSON.parse(readFileSync(0, 'utf8'));
const root = resolve(process.argv[2]);
const pkg = JSON.parse(readFileSync(resolve(root, 'package.json'), 'utf8'));
assert.equal(pkg.name, 'openai');
assert.equal(cfg.sdk, 'node-' + pkg.version);
assert.equal(new URL(cfg.base).hostname, '127.0.0.1');
const {default: OpenAI} = await import(pathToFileURL(resolve(root, 'index.mjs')));
mkdirSync(cfg.output, {mode: 0o700});
const requests = [], captures = [];
async function observe(input, init) {
  const req = new Request(input, init);
  const slot = requests.length + 1, url = new URL(req.url);
  assert.ok(slot <= 5);
  assert.equal(url.origin, new URL(cfg.base).origin);
  writeFileSync(resolve(cfg.output, slot + '.request'), Buffer.from(await req.clone().arrayBuffer()),
                {flag: 'wx'});
  const res = await fetch(req);
  requests.push({method: req.method, path: url.pathname, query: url.search.slice(1),
    status: res.status, trace: res.headers.get('x-request-id'),
    media: (res.headers.get('content-type') || '').split(';')[0],
    lang: req.headers.get('x-stainless-lang'), version: req.headers.get('x-stainless-package-version')});
  const copy = res.clone();
  captures.push((async () => {
    const chunks = [];
    let total = 0;
    for await (const chunk of copy.body) {
      total += chunk.byteLength;
      assert.ok(total <= 1024 * 1024);
      chunks.push(chunk);
    }
    writeFileSync(resolve(cfg.output, slot + '.wire'), Buffer.concat(chunks), {flag: 'wx'});
  })());
  return res;
}
async function consume(stream, expected) {
  const events = [];
  stream.on('event', event => events.push(event.event));
  const messages = await readAssistantMessages(stream, expected);
  const run = await stream.finalRun();
  return {events, run, steps: (await stream.finalRunSteps()).map(s => s.id), messages};
}
const client = key => new OpenAI({apiKey: key, baseURL: cfg.base, maxRetries: 0, timeout: 65000, fetch: observe});
const owner = client(cfg.owner), other = client(cfg.other);
const bot = await owner.beta.assistants.create(cfg.assistant);
const threads = owner.beta.threads;
const created = await consume(threads.createAndRunStream({
  ...cfg.named, assistant_id: bot.id, thread: {messages: [cfg.question]}}), {assistantId: bot.id});
const {id, thread_id, required_action, status} = created.run;
assert.equal(status, 'requires_action');
const [call] = required_action.submit_tool_outputs.tool_calls;
assert.equal(required_action.submit_tool_outputs.tool_calls.length, 1);
assert.equal(call.function.name, 'get_release');
assert.deepEqual(JSON.parse(call.function.arguments), {});
let error;
await assert.rejects(other.beta.threads.runs.retrieve(id, {thread_id}), exc => {
  error = {class: exc.constructor.name, code: exc.code};
  return exc instanceof OpenAI.NotFoundError && exc.status === 404;
});
const revision = JSON.parse(readFileSync(cfg.publication, 'utf8')).publication_revision;
const toolOutputs = [{tool_call_id: call.id, output: String(revision)}];
const expected = {threadId: thread_id, assistantId: bot.id};
const submitted = await consume(threads.runs.submitToolOutputsStream(id, {thread_id, tool_outputs: toolOutputs}),
  {...expected, runId: id, toolOutputs});
const continued = await consume(threads.runs.stream(thread_id, {...cfg.ordinary, assistant_id: bot.id}), expected);
await Promise.all(captures);
console.log(JSON.stringify({sdk: cfg.sdk, assistant: bot.id, revision, streams: [created, submitted, continued], error, requests}));

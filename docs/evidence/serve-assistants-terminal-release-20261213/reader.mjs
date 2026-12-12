// Exercise one real Run using the selected SDK and the supplied distribution reader.
import assert from 'node:assert/strict';
import {createHash} from 'node:crypto';
import {readFileSync, writeFileSync} from 'node:fs';
import {join} from 'node:path';
import {pathToFileURL} from 'node:url';
import {gzipSync} from 'node:zlib';

const cfg = JSON.parse(readFileSync(0, 'utf8'));
const {default: OpenAI} = await import(pathToFileURL(join(cfg.sdk, 'index.mjs')));
const {readAssistantMessages} = await import(pathToFileURL(cfg.reader));
const version = JSON.parse(readFileSync(join(cfg.sdk, 'package.json'))).version;
const sha = value => createHash('sha256').update(value).digest('hex');
assert.equal(new URL(cfg.base).hostname, '127.0.0.1');
assert.equal(sha(readFileSync(cfg.reader)), cfg.reader_sha256);
const wire = {}, receipts = [], copies = [], labels = new Set();
const limit = 2 << 20;
function observed(label, owner) {
  return async (input, init) => {
    assert(!labels.has(label) && labels.size < 13);
    labels.add(label);
    const req = new Request(input, init);
    const url = new URL(req.url);
    assert.equal(url.origin, new URL(cfg.base).origin);
    assert.equal(req.headers.get('authorization'), 'Bearer ' + cfg.keys[owner]);
    const body = await req.clone().text();
    assert(body.length < limit);
    const res = await fetch(req);
    const row = {name: label, method: req.method, path: url.pathname + url.search,
      request: body, http_status: res.status};
    receipts.push(row);
    const copy = res.clone();
    copies.push((async () => {
      const chunks = [];
      let total = 0;
      for await (const chunk of copy.body) {
        total += chunk.byteLength;
        assert(total < limit);
        chunks.push(chunk);
      }
      const raw = Buffer.concat(chunks);
      assert(!Object.values(cfg.keys).some(key => raw.includes(key)));
      wire[label] = raw.toString('utf8');
      row.sha256 = sha(raw);
    })());
    return res;
  };
}
function client(label, owner = 'alpha') {
  return new OpenAI({apiKey: cfg.keys[owner], baseURL: cfg.base, fetch: observed(label, owner),
    maxRetries: 0, timeout: 90000});
}
async function invalid(label, path, raw, param) {
  const response = await observed(label, 'alpha')(cfg.base + path, {method: 'POST',
    headers: {'authorization': 'Bearer ' + cfg.keys.alpha, 'content-type': 'application/json',
      'openai-beta': 'assistants=v2'}, body: raw});
  assert.equal(response.status, 400);
  assert.equal((await response.json()).error.param, param);
}
async function exercise() {
  await invalid('bad_temperature', '/assistants',
    '{"model":' + JSON.stringify(cfg.model) + ',"temperature":2.00000000000000000001}', 'temperature');
  await invalid('bad_thread', '/threads', 'null', 'body');
  const bot = await client('assistant').beta.assistants.create({
    model: cfg.model, temperature: 0, top_p: 0.75, reasoning_effort: 'none'});
  await invalid('bad_top_p', '/assistants/' + bot.id, '{"top_p":1.00000000000000000001}', 'top_p');
  assert.deepEqual(await client('check_assistant').beta.assistants.retrieve(bot.id), bot);
  const stream = client('stream').beta.threads.createAndRunStream({
    assistant_id: bot.id, max_completion_tokens: 768,
    thread: {messages: [{role: 'user', content:
      'Write a short operations handover in four paragraphs. Cover checking service readiness, ' +
      'reading the status of a cancelled request, checking logs, and confirming the next request works.'}]}});
  const frames = [];
  let started, cancel;
  stream.on('event', frame => {
    frames.push(frame.event);
    if (frame.event === 'thread.run.created') started = frame.data;
    if (frame.event === 'thread.message.delta' && !cancel &&
        frame.data.delta.content?.some(p => p.text?.value || p.refusal)) {
      assert(started);
      cancel = client('cancel').beta.threads.runs.cancel(started.id, {thread_id: started.thread_id});
      // Start the POST before the next token arrives. Retain its result for the comparison below.
      cancel = Promise.resolve(cancel);
      cancel.catch(() => {});
    }
  });
  const messages = await readAssistantMessages(stream);
  const run = await stream.finalRun();
  assert.equal(messages.length, 1);
  const [message] = messages;
  assert(cancel);
  assert.equal(run.status, 'cancelled');
  assert.deepEqual(await cancel, run);
  assert.equal(run.temperature, 0);
  assert.equal(run.top_p, 0.75);
  assert.equal(message.status, 'incomplete');
  assert.deepEqual(message.incomplete_details, {reason: 'run_cancelled'});
  assert.deepEqual(frames.slice(-3), ['thread.message.incomplete', 'thread.run.step.cancelled', 'thread.run.cancelled']);
  const steps = await stream.finalRunSteps();
  assert.equal(steps.length, 1);
  const [step] = steps;
  const ids = {thread_id: run.thread_id};
  const partial = message.content.map(p => p.type === 'text' ? p.text.value : p.refusal).join('');
  assert(partial.length && step.step_details.message_creation.message_id === message.id);
  assert.deepEqual(await client('message').beta.threads.messages.retrieve(message.id, ids), message);
  assert.deepEqual(await client('run').beta.threads.runs.retrieve(run.id, ids), run);
  assert.deepEqual(await client('step').beta.threads.runs.steps.retrieve(step.id, {...ids, run_id: run.id}), step);
  assert.deepEqual((await client('messages').beta.threads.messages.list(run.thread_id, {run_id: run.id})).data, [message]);
  await assert.rejects(client('foreign', 'beta').beta.threads.messages.retrieve(message.id, ids),
    error => error instanceof OpenAI.NotFoundError && error.status === 404);
  const follow = await client('chat').chat.completions.create({model: cfg.model, temperature: 0,
    reasoning_effort: 'none', max_tokens: 64, messages: [{role: 'user', content: 'What is 17 + 25? Reply only with the number.'}]});
  const answer = follow.choices[0].message.content.trim();
  assert.equal(answer, '42');
  await Promise.all(copies);
  assert.equal(receipts.length, 13);
  return {capacity: cfg.capacity, id: run.id, thread: run.thread_id, assistant: bot.id, message: message.id,
    step: step.id, partial_type: message.content[0].type, partial_sha256: sha(partial), reason: 'run_cancelled',
    stored_matches: true, events: frames.length, final_event: frames.at(-1), foreign_status: 404,
    invalid_requests: 3, answer, requests: receipts.length, model_requests: 2, official_node: version,
    reader_sha256: cfg.reader_sha256, revision: cfg.revision, source_sha256: cfg.source_sha256,
    endpoint_receipts: receipts};
}
try {
  const result = await exercise();
  writeFileSync(join(cfg.output, 'http.json.gz'), gzipSync(JSON.stringify(wire)), {flag: 'wx'});
  console.log(JSON.stringify(result));
} catch (error) {
  await Promise.allSettled(copies);
  writeFileSync(join(cfg.output, 'partial.http.json.gz'), gzipSync(JSON.stringify({wire, receipts})), {flag: 'wx'});
  throw error;
}

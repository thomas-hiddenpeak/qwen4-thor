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
    assert(!labels.has(label) && labels.size < (cfg.visual ? 17 : 13));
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
  async function completed(stream) {
    const frames = [];
    stream.on('event', frame => frames.push(frame.event));
    const messages = await readAssistantMessages(stream);
    const run = await stream.finalRun();
    const steps = await stream.finalRunSteps();
    assert.equal(messages.length, 1);
    assert.equal(steps.length, 1);
    const [message] = messages, [step] = steps;
    assert.equal(run.status, 'completed');
    assert.equal(message.status, 'completed');
    assert.equal(step.status, 'completed');
    assert.equal(frames.at(-1), 'thread.run.completed');
    assert.equal(message.run_id, run.id);
    assert.equal(step.step_details.message_creation.message_id, message.id);
    assert(message.content.length > 0 && message.content.every(p => p.type === 'text'));
    const text = message.content.map(p => p.text.value).join('');
    assert(text.trim() && !text.includes('<q4t_refusal>'));
    return {run, message, step, text, frames};
  }
  const first = await completed(stream);
  const paragraphs = first.text.trim().split(/\n\s*\n/);
  assert.equal(paragraphs.length, 4, first.text);
  const topics = [/readiness|ready|health/i, /cancel/i,
    /log/i, /request/i];
  assert(paragraphs.every((line, i) => topics[i].test(line)), first.text);
  const thread = first.run.thread_id, ids = {thread_id: thread};
  assert.deepEqual(await client('message').beta.threads.messages.retrieve(first.message.id, ids), first.message);
  assert.deepEqual(await client('step').beta.threads.runs.steps.retrieve(first.step.id,
    {...ids, run_id: first.run.id}), first.step);
  await assert.rejects(client('foreign', 'beta').beta.threads.messages.retrieve(first.message.id, ids),
    e => e instanceof OpenAI.NotFoundError && e.status === 404);
  const record = 'Release record: revision ' + cfg.revision + ', desired service state ' + cfg.desired +
    ', ' + cfg.protected_files + " protected files verified. Write a single sentence for the operator's log containing all three recorded facts.";
  const user = await client('next_message').beta.threads.messages.create(thread, {role:'user', content:record});
  assert.equal(user.thread_id, thread);
  const last = await completed(client('next_run').beta.threads.runs.stream(thread, {
    assistant_id: bot.id, max_completion_tokens:768}));
  assert.equal(last.run.thread_id, thread);
  assert.notEqual(last.run.id, first.run.id);
  const answer = last.text.trim();
  assert.equal((answer.match(/[.!?](?=\s|$)/g) || []).length, 1, answer);
  for (const term of [String(cfg.revision), cfg.desired, String(cfg.protected_files)]) {
    assert(new RegExp('\\b' + term + '\\b','i').test(answer), answer);
  }
  assert(/file/i.test(answer), answer);
  assert.deepEqual(await client('run').beta.threads.runs.retrieve(last.run.id, ids), last.run);
  assert.deepEqual((await client('messages').beta.threads.messages.list(thread, {run_id:last.run.id})).data,
    [last.message]);
  let visual;
  if (cfg.visual) {
    const emitted = await client('dispatch').responses.create({...cfg.visual.dispatch, model:cfg.model});
    assert.equal(emitted.status, 'completed');
    const calls = emitted.output.filter(v => v.type === 'function_call');
    assert.equal(calls.length, 2);
    assert(calls.every(v => v.name === 'read_panel'));
    const slots = calls.map(v => JSON.parse(v.arguments).slot);
    assert.deepEqual([...slots].sort(), ['alpha','beta']);
    assert.equal(new Set(calls.map(v => v.call_id)).size, 2);
    const reversed = [...calls].reverse();
    const input = swap => reversed.map(v => {
      let slot = JSON.parse(v.arguments).slot;
      if (swap) slot = slot === 'alpha' ? 'beta' : 'alpha';
      return {type:'function_call_output', call_id:v.call_id, output:[
        {type:'input_image',image_url:cfg.visual.images[slot],detail:'auto'}]};
    });
    const options = {...cfg.visual.follow, model:cfg.model, previous_response_id:emitted.id};
    const stream = await client('reversed').responses.create({...options,input:input(false),stream:true});
    const frames = [];
    for await (const event of stream) frames.push(event);
    assert(frames.every((v, i) => v.sequence_number===i));
    assert.equal(frames.at(-1).type,'response.completed');
    const completed = frames.at(-1).response;
    function colors(response) {
      assert.equal(response.status,'completed');
      assert.equal(response.previous_response_id,emitted.id);
      return JSON.parse(response.output.filter(v => v.type==='message')
        .flatMap(v => v.content.filter(p => p.type==='output_text').map(p => p.text)).join(''));
    }
    const ordinary = colors(completed);
    assert.deepEqual(ordinary,{alpha:'red',beta:'green'});
    const swapped = await client('swapped').responses.create({...options,input:input(true),stream:false});
    const swappedColors = colors(swapped);
    assert.deepEqual(swappedColors,{alpha:'green',beta:'red'});
    const history = await client('history').responses.inputItems.list(completed.id,{order:'asc',limit:100});
    const stored = history.data.filter(v => v.type==='function_call_output');
    assert.deepEqual(stored.map(v => [v.call_id,v.output[0].image_url]),
      input(false).map(v => [v.call_id,v.output[0].image_url]));
    visual = {parent:emitted.id, result:completed.id, swap:swapped.id, calls:calls.map(v => v.call_id),
      submitted:stored.map(v => v.call_id), ordinary, swapped:swappedColors, frames:frames.length};
  }
  await Promise.all(copies);
  assert.equal(receipts.length, cfg.visual ? 17 : 13);
  return {capacity:cfg.capacity, id:first.run.id, thread, assistant:bot.id, message:first.message.id,
    step:first.step.id, handover_type:'text', handover_sha256:sha(first.text), reason:last.run.status,
    continuation:last.run.id, continuation_message:last.message.id, paragraphs:paragraphs.length,
    stored_matches:true, events:first.frames.length, continuation_events:last.frames.length,
    final_event:last.frames.at(-1), foreign_status:404, invalid_requests:3, answer,
    requests:receipts.length, model_requests:cfg.visual ? 5 : 2, ...(visual ? {visual} : {}), official_node:version, reader_sha256:cfg.reader_sha256,
    revision:cfg.revision, source_sha256:cfg.source_sha256, endpoint_receipts:receipts};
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

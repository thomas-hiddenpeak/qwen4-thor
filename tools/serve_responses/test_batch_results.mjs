import assert from 'node:assert/strict';
import { createHash } from 'node:crypto';
import { readFileSync } from 'node:fs';
import test from 'node:test';
import { indexBatchResults, readBatchGeneration } from './batch_results.mjs';

const root = new URL('../../docs/evidence/serve-batch-business-20261111/',import.meta.url);
const read = name => readFileSync(new URL(name,root));

function fixture(name = 'chat', poll = 6) {
  const batch = JSON.parse(read(name + '-poll-' + poll + '.wire'));
  const {input_file_id, endpoint, completion_window} = batch;
  const created = batch[batch.status + '_at'];
  const plan = [['error','_errors.jsonl'], ['output','_output.jsonl']];
  const files = plan.filter(([lane]) => batch[lane+'_file_id'] != null).map(([lane, suffix]) => {
    const chunks = read(name + '-' + lane + '.wire');
    const file = {id:batch[lane+'_file_id'], bytes:chunks.length, object:'file',
      created_at:created, expires_at:created+2592000,
      status:'processed', purpose:'batch_output', filename:batch.id + suffix};
    return {file,chunks};
  });
  return {batch, options:{batchId:batch.id, request:{input_file_id, endpoint, completion_window},
    files, inputBytes:read(name + '-input.jsonl')}};
}

function ranges(ref, options) {
  const output = options.files.find(entry => entry.file.id === ref.file_id).chunks;
  return {
    inputLine: options.inputBytes.subarray(ref.input_offset, ref.input_offset + ref.input_bytes),
    resultLine: output.subarray(ref.offset, ref.offset + ref.bytes),
  };
}

test('Check both exact ranges on a 200, keep the old index and HTTP errors separate', async () => {
  const {batch, options} = fixture();
  const [old] = await indexBatchResults(batch, options);
  const [first, second] = await indexBatchResults(batch, {...options, bindInputs:true});
  const lines = ranges(first, options);
  assert(!Object.hasOwn(old, 'input_sha256'));
  assert.equal(first.input_sha256, createHash('sha256').update(lines.inputLine).digest('hex'));
  assert.equal(readBatchGeneration(first, lines).message.content, '42');
  for (const ref of [old, second]) assert.throws(() => readBatchGeneration(ref, lines));
  for (const [key, bytes] of Object.entries(lines)) {
    const changed = Uint8Array.from(bytes);
    changed[changed.length - 2] ^= 1;
    assert.throws(() => readBatchGeneration(first, {...lines,[key]:changed}), /digest/);
  }
  for (const key of ['custom_id','id','request_id','model','endpoint']) {
    assert.throws(() => readBatchGeneration({...first,[key]:'changed'}, lines));
  }
});

test('Keep fractional logprobs without rounding a fractional choice index', async () => {
  const {batch,options} = fixture();
  options.inputBytes = Buffer.from(options.inputBytes.toString().replace(
    '"temperature":0', '"temperature":0,"logprobs":true'));
  const output = options.files.at(-1);
  output.chunks = Buffer.from(output.chunks.toString().replace('"logprobs":null',
    '"logprobs":{"content":[{"token":"42","logprob":-0.125,"bytes":[52,50],"top_logprobs":[]}],"refusal":null}'));
  output.file.bytes = output.chunks.length;
  const [ref] = await indexBatchResults(batch, {...options,bindInputs:true});
  assert.equal(readBatchGeneration(ref, ranges(ref,options)).logprobs.content[0].logprob, -0.125);
});

test('A cancelled HTTP 200 remains cancelled', async () => {
  const {batch, options} = fixture('cancel', 2);
  const [ref] = await indexBatchResults(batch, {...options,bindInputs:true});
  assert.equal(ref.status_code, 200);
  assert.equal(readBatchGeneration(ref,ranges(ref,options)).status, 'cancelled');
});

test('Read Responses tools and answers by byte offset after chunk reuse and no final input LF', async () => {
  const {batch, options} = fixture('responses', 27);
  options.inputBytes = Buffer.from(options.inputBytes.toString().trimEnd());
  async function* split() {
    const byte = Buffer.alloc(1);
    for (const value of options.inputBytes) {
      byte[0] = value;
      yield byte;
    }
  }
  const [a,b] = await indexBatchResults(batch, {...options, bindInputs:true, inputBytes:split()});
  assert.equal(b.input_offset + b.input_bytes, options.inputBytes.length);
  for (const ref of [b,a,b]) {
    const result = readBatchGeneration(ref, ranges(ref,options));
    assert.equal(result.output[0].type, ref === a ? 'function_call' : 'message');
  }
  assert.throws(() => readBatchGeneration(a, {...ranges(a,options), inputLine:ranges(b,options).inputLine}));
});

test('Reindexing cannot bypass checks on choices, declarations or tool arguments', async () => {
  for (const [name, poll, before, after] of [
    ['chat', 6, '"index":0', '"index":1'],
    ['chat', 6, '"index":0', '"index":1e-400'],
    ['chat', 6, '"role":"assistant"', '"role":"tool"'],
    ['responses', 27, '"name":"read_project_record"', '"name":"other"'],
    ['responses', 27, '"arguments":"{', '"arguments":"!'],
    ['responses', 27, 'docs/MODEL.md', 'docs/OTHER.md'],
    ['responses', 27, '"body":{', '"body":{"note":{"status_code":1e-500},'],
    ['responses', 27, '"body":{', '"body":{"note":{"completed_at":1e-500},'],
  ]) {
    const {batch, options} = fixture(name, poll);
    const output = options.files.at(-1);
    assert(output.chunks.includes(before));
    output.chunks = Buffer.from(output.chunks.toString().replace(before, after));
    output.file.bytes = output.chunks.length;
    const [ref] = await indexBatchResults(batch, {...options,bindInputs:true});
    assert.throws(() => readBatchGeneration(ref, ranges(ref, options)), after);
  }
});

test('Retain refusal and length, reject undeclared tools', async () => {
  for (const [finish, fields] of [
    ['length', {content:'4'}],
    ['stop', {content:null, refusal:'declined'}],
    ['tool_calls', {content:null, tool_calls:[
      {id:'call_1',type:'function',function:{name:'undeclared',arguments:'{}'}},
    ]}],
  ]) {
    const {batch, options} = fixture();
    const output = options.files.at(-1);
    const row = JSON.parse(output.chunks);
    const choice = row.response.body.choices[0];
    choice.finish_reason = finish;
    Object.assign(choice.message, fields);
    output.chunks = Buffer.from(JSON.stringify(row) + '\n');
    output.file.bytes = output.chunks.length;
    const [ref] = await indexBatchResults(batch, {...options,bindInputs:true});
    if (finish === 'tool_calls') {
      assert.throws(() => readBatchGeneration(ref, ranges(ref,options)), /outside request selection/);
    } else {
      const result = readBatchGeneration(ref, ranges(ref,options));
      assert.equal(result.finish_reason, finish);
      assert.equal(result.message.refusal, fields.refusal);
    }
  }
});

test('Chat echoes the original row alias while Batch reports the canonical model', async () => {
  const {batch,options} = fixture();
  const alias = bytes => Buffer.from(bytes.toString().replace(batch.model, 'org/test-alias'));
  options.inputBytes = alias(options.inputBytes);
  await assert.rejects(indexBatchResults(batch, options), /wrong response model/);
  const entry = options.files[1];
  entry.chunks = alias(entry.chunks);
  entry.file.bytes = entry.chunks.length;
  assert.equal((await indexBatchResults(batch, options)).length, 2);
});

test('each result File uses its own creation time and the original TTL', async () => {
  const {batch,options} = fixture();
  options.request.output_expires_after = {anchor:'created_at', seconds:3600};
  for (const [number, {file}] of options.files.entries()) {
    await assert.rejects(indexBatchResults(batch,options),/expiry/);
    file.created_at -= number;
    file.expires_at = file.created_at + 3600;
  }
  assert.equal((await indexBatchResults(batch,options)).length,2);
});

test('index follows the input even when the error download arrives first', async () => {
  const {batch,options} = fixture();
  const rows = await indexBatchResults(batch, options);
  assert.deepEqual({batch,options},fixture());
  assert.deepEqual(rows.map(r => [r.custom_id,r.status_code]), [['chat-0',200],['chat-1',502]]);
  assert.equal(rows[1].error_code,'structured_output_incomplete');
  for (const [i,row] of rows.entries()) {
    const {file,chunks} = options.files[1-i];
    assert.deepEqual([row.index,row.offset,row.file_id,row.bytes],[i,0,file.id,chunks.length]);
    assert.equal(row.sha256,createHash('sha256').update(chunks).digest('hex'));
  }
});

test('freeze task and file identity before awaiting bytes', async () => {
  const {batch,options} = fixture();
  const expected = await indexBatchResults(batch, options);
  const promise = indexBatchResults(batch, options);
  batch.request_counts.failed = 0;
  batch.status = 'failed';
  options.files[1].file = {};
  assert.deepEqual(await promise,expected);
});

test('an async source can reuse the same one-byte view', async () => {
  const {batch,options} = fixture();
  const expected = await indexBatchResults(batch, options);
  async function* split(data) {
    const view = new Uint8Array(1);
    for (const byte of data) {
      view[0] = byte;
      yield view;
    }
  }
  options.inputBytes = split(options.inputBytes);
  for (const file of options.files) file.chunks = split(file.chunks);
  assert.deepEqual(await indexBatchResults(batch, options),expected);
});

test('a late read error never returns a partial index', async () => {
  const {batch,options} = fixture();
  async function* broken(raw) {
    yield raw;
    throw new Error('download interrupted');
  }
  const entry = options.files[1];
  entry.chunks = broken(entry.chunks);
  await assert.rejects(indexBatchResults(batch, options),/download interrupted/);
});

test('check the task, both files and full input before returning', async () => {
  for (const change of [
    (b,o) => { o.request.input_file_id = 'other'; },
    (b,o) => { o.batchId = 'batch_'+'0'.repeat(32); },
    (b,o) => { o.files[1].file.filename = o.files[0].file.filename; },
    (b,o) => { o.files[0].file.bytes++; },
    b => { b.request_counts.total++; },
    (b,o) => o.files.pop(),
    (b,o) => { o.files[0] = o.files[1]; },
    (b,o) => { o.files[0].chunks = Buffer.from(o.files[0].chunks.toString().replace('"status_code":502','"status_code":200')); },
    (b,o) => { o.files[1].chunks[o.files[1].chunks.length-1] = 32; },
    (b,o) => { o.inputBytes = Buffer.from(o.inputBytes.toString().replace('chat-1','chat-0')); },
  ]) {
    const {batch,options} = fixture();
    change(batch,options);
    await assert.rejects(indexBatchResults(batch, options),TypeError);
  }
});

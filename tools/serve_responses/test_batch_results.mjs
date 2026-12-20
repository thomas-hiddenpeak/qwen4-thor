import assert from 'node:assert/strict';
import { createHash } from 'node:crypto';
import { readFileSync } from 'node:fs';
import test from 'node:test';
import { indexBatchResults } from './batch_results.mjs';

const root = new URL('../../docs/evidence/serve-batch-business-20261111/',import.meta.url);
const read = name => readFileSync(new URL(name,root));

function fixture() {
  const batch = JSON.parse(read('chat-poll-6.wire'));
  const {input_file_id, endpoint, completion_window} = batch;
  const files = [['error','_errors.jsonl'], ['output','_output.jsonl']].map(([lane, suffix]) => {
    const chunks = read('chat-' + lane + '.wire');
    const file = {id:batch[lane+'_file_id'], bytes:chunks.length, object:'file',
      created_at:batch.completed_at, expires_at:batch.completed_at+2592000,
      status:'processed', purpose:'batch_output', filename:batch.id + suffix};
    return {file,chunks};
  });
  return {batch, options:{batchId:batch.id, request:{input_file_id, endpoint, completion_window},
    files, inputBytes:read('chat-input.jsonl')}};
}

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

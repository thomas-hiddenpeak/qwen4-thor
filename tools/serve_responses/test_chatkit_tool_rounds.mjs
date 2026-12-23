import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {test} from 'node:test';
import {gunzipSync} from 'node:zlib';
import {completeReads, single} from './chatkit_tool_rounds.mjs';

const archive = new URL('../../docs/evidence/serve-chatkit-tool-output-20261208/fallback-wire.json.gz', import.meta.url);
const {primary} = JSON.parse(gunzipSync(readFileSync(archive)));

function events(label) {
  const name = single(Object.keys(primary), key => key.endsWith('-' + label + '.wire'));
  return primary[name].split(/\r?\n/).filter(line => line.startsWith('data: '))
    .map(line => JSON.parse(line.slice(6)));
}

function pending(rows) {
  return single(rows, row => row.type === 'thread.item.done' && row.item.type === 'client_tool_call').item;
}

function execute(initial, replies, result, expected, reads, limit = 2) {
  return completeReads(initial, {name: 'read_release', field: initial.arguments.field, limit,
    lookup(field) {
      reads.push(field);
      return {result, expected};
    },
    async submit(round, value) {
      assert.deepEqual(value, result);
      return replies[round];
    }
  });
}

for (const [kind, result, expected] of [['missing', null, 'MISSING'], ['started', false, 'false']]) {
  test('finish both recorded ' + kind + ' callbacks', async () => {
    const initial = pending(events(kind + '-create'));
    const replies = [events(kind + '-fill'), events(kind + '-fill-2')];
    const reads = [];
    const done = await execute(initial, replies, result, expected, reads);
    assert.deepEqual(reads, [initial.arguments.field, initial.arguments.field]);
    assert.deepEqual(done.completed.map(item => item.call_id), [initial.call_id, pending(replies[0]).call_id]);
    assert.equal(done.answer, expected);
    assert.equal(done.outstanding, null);
  });
}

test('return the next pending call when the customer budget ends', async () => {
  const initial = pending(events('missing-create'));
  const next = events('missing-fill');
  const reads = [];
  const limited = await execute(initial, [next], null, 'MISSING', reads, 1);
  assert.equal(reads.length, 1);
  assert.equal(limited.answer, null);
  assert.deepEqual(limited.outstanding, pending(next));
});

test('reject a repeated ID or a different field before the second lookup', async () => {
  const initial = pending(events('missing-create'));
  for (const modify of [
    item => { item.call_id = initial.call_id; },
    item => { item.arguments.field = 'publication'; }
  ]) {
    const next = events('missing-fill');
    modify(pending(next));
    const reads = [];
    await assert.rejects(execute(initial, [next], null, 'MISSING', reads), assert.AssertionError);
    assert.deepEqual(reads, ['incident_ticket']);
  }
});

test('preserve an incorrect answer alongside the actual boolean result', async () => {
  const initial = pending(events('started-create'));
  const last = events('started-fill-2');
  const message = single(last, row => row.type === 'thread.item.done' && row.item.type === 'assistant_message');
  message.item.content[0].text = JSON.stringify({answer: 'true'});
  const observed = await execute(initial, [events('started-fill'), last], false, 'false', []);
  assert.equal(observed.result, false);
  assert.equal(observed.answer, 'true');
  assert.equal(observed.expected, 'false');
});

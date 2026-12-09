import assert from 'node:assert/strict';
import test from 'node:test';
import { readResponseTerminal, ResponseStreamError, ResponseStreamProtocolError } from './stream_client.mjs';

test('completed, failed and incomplete keep the original resource', async () => {
  for (const status of ['completed', 'failed', 'incomplete']) {
    const response = { id: 'resp_1', status, output: [{ arguments: '{' }] };
    assert.equal(await readResponseTerminal([{ type: 'response.' + status, response }]), response);
  }
});

test('in-band errors preserve lookup details and transport errors propagate', async () => {
  const response = { id: 'resp_1', status: 'completed' };
  const event = { type: 'error', code: 'object_commit_unknown', param: null,
    message: 'Retrieve resp_1 before retrying', sequence_number: 16 };
  await assert.rejects(readResponseTerminal([{ type: 'response.created', response }, event]), error =>
    error instanceof ResponseStreamError && error.event === event && error.response_id === 'resp_1'
    && error.message === event.message && error.code === event.code && error.sequence_number === 16 && error.param === null);
  await assert.rejects(readResponseTerminal([{ type: 'response.completed', response }, event]), error =>
    error instanceof ResponseStreamError && error.event === event);
  const failure = new Error('connection lost');
  async function* broken() {
    yield { type: 'response.completed', response };
    throw failure;
  }
  await assert.rejects(readResponseTerminal(broken()), error => error === failure);
});

test('a missing, duplicated or contradictory terminal cannot be committed', async () => {
  const response = { id: 'resp_1', status: 'completed' };
  const final = { type: 'response.completed', response };
  for (const events of [[], [final, final], [final, { type: 'response.in_progress' }],
    [{ type: 'response.failed', response }], [{ type: 'response.completed' }],
    [{ type: 'response.completed', response: { id: 'other', status: 'completed' } }]]) {
    await assert.rejects(readResponseTerminal(events, { responseId: 'resp_1' }), error =>
      error instanceof ResponseStreamProtocolError && error.response_id === 'resp_1');
  }
});

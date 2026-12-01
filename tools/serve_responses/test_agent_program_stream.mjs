import assert from 'node:assert/strict';
import test from 'node:test';
import {finishProgramStream} from './agent_program_stream.mjs';

const selection = {path: 'docs/MODEL.md', start_line: 1, line_count: 3};
const action = {turn_id: 'turn_one', call_id: 'call_p_' + 'a'.repeat(56),
  name: 'select_project_record', arguments: {}};

function pendingTurn({endEarly = false, completed = action.turn_id} = {}) {
  let submitted = false;
  const received = [];
  const sessions = {
    async retrieve(id) {
      assert.equal(id, 'session_one');
      return {status: 'requires_action', required_actions: [action]};
    },
    events: {create(id, body) {
      assert.equal(id, 'session_one');
      assert.deepEqual(body.events, [{type: 'agent.session.input.tool_result', turn_id: 'turn_one',
        call_id: action.call_id, success: true, output: JSON.stringify(selection)}]);
      submitted = true;
      return {asResponse: async () => ({status: 202})};
    }},
  };
  const peerSessions = {events: {async create() {
    assert.equal(submitted, false);
    throw Object.assign(new Error('cross-client'), {status: 404});
  }}};
  async function* events() {
    yield {type: 'agent.session.created', session: {id: 'session_one'}};
    yield {type: 'agent.session.requires_action'};
    assert.ok(submitted, 'the provider is still waiting for the client callback');
    if (!endEarly) {
      yield {type: 'agent.session.turn.item.done', item: {type: 'message'}};
      yield {type: 'agent.session.turn.completed', turn_id: completed};
      yield {type: 'agent.session.idle'};
    }
  }
  return {run: () => finishProgramStream(events(), sessions, peerSessions, selection, i => received.push(i)),
    received};
}

test('submits a callback before reading the rest of the same stream', async () => {
  const fixture = pendingTurn();
  const receipt = await fixture.run();
  assert.equal(receipt.completedTurn, action.turn_id);
  assert.equal(receipt.eventCount, 5);
  assert.match(receipt.eventDigest, /^[a-f0-9]{64}$/);
  assert.deepEqual(fixture.received, [{type: 'message'}]);
});

test('rejects an interrupted stream or completion from another turn', async () => {
  await assert.rejects(pendingTurn({endEarly: true}).run(), assert.AssertionError);
  await assert.rejects(pendingTurn({completed: 'turn_different'}).run(), assert.AssertionError);
});

import assert from 'node:assert/strict';
import {createHash} from 'node:crypto';

export const programCall = /^call_p_[0-9a-f]{56}$/;

// A requires_action event keeps this stream open until the caller submits its result.
export async function finishProgramStream(stream, sessions, peerSessions, selection, inspectItem) {
  const streamHash = createHash('sha256');
  let eventCount = 0, id, action, completedTurn, lastEvent;
  for await (const event of stream) {
    if (event.type === 'agent.session.created') id = event.session.id;
    if (event.item) inspectItem(event.item);
    streamHash.update(JSON.stringify(event) + '\n');
    ++eventCount;
    lastEvent = event.type;
    if (event.type === 'agent.session.requires_action') {
      assert.ok(id && !action);
      const pending = await sessions.retrieve(id);
      assert.equal(pending.status, 'requires_action');
      assert.equal(pending.required_actions.length, 1);
      [action] = pending.required_actions;
      assert.equal(action.name, 'select_project_record');
      assert.deepEqual(action.arguments, {});
      assert.match(action.call_id, programCall);
      const result = {events: [{type: 'agent.session.input.tool_result', turn_id: action.turn_id,
        call_id: action.call_id, success: true, output: JSON.stringify(selection)}]};
      await assert.rejects(peerSessions.events.create(id, result), e => e.status === 404);
      assert.equal((await sessions.events.create(id, result).asResponse()).status, 202);
    }
    if (event.type === 'agent.session.turn.completed') {
      assert.ok(action && !completedTurn);
      completedTurn = event.turn_id;
    }
  }
  assert.ok(id && action);
  assert.equal(completedTurn, action.turn_id);
  assert.equal(lastEvent, 'agent.session.idle');
  return {id, action, completedTurn, lastEvent, eventCount, eventDigest: streamHash.digest('hex')};
}

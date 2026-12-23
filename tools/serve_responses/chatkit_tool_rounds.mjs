// Follow serial client tool requests and retain each completed call for history checks.
import assert from 'node:assert/strict';

export function single(items, predicate) {
  const matches = items.filter(predicate);
  assert.equal(matches.length, 1);
  return matches[0];
}
export function verifyPending(item, name, field) {
  assert.equal(item.type, 'client_tool_call');
  assert.equal(item.name, name);
  assert.equal(item.status, 'pending');
  assert.deepEqual(item.arguments, {field});
  assert.equal(Object.hasOwn(item, 'output'), false);
}

export async function completeReads(initial, {name, field, limit, lookup, submit}) {
  const completed = [];
  const seenCalls = new Set();
  let pending = initial;
  let result, expected;
  for (let round = 0; round < limit; ++round) {
    verifyPending(pending, name, field);
    assert.ok(!seenCalls.has(pending.call_id), 'tool call ID already executed');
    seenCalls.add(pending.call_id);
    ({result, expected} = lookup(pending.arguments.field));
    const events = await submit(round, result);
    const item = single(events, event => event.type === 'thread.item.replaced').item;
    assert.equal(item.id, pending.id);
    assert.equal(item.call_id, pending.call_id);
    assert.equal(item.status, 'completed');
    assert.equal(Object.hasOwn(item, 'output'), result !== null);
    if (result !== null) assert.deepEqual(item.output, result);
    completed.push(item);

    const done = events.filter(event => event.type === 'thread.item.done').map(event => event.item);
    const following = done.filter(row => row.type === 'client_tool_call');
    if (!following.length) {
      const message = single(done, row => row.type === 'assistant_message');
      const value = JSON.parse(message.content.map(part => part.text).join(''));
      assert.deepEqual(Object.keys(value), ['answer']);
      assert.equal(typeof value.answer, 'string');
      return {completed, result, expected, answer: value.answer, outstanding: null};
    }
    assert.equal(following.length, 1);
    pending = following[0];
    verifyPending(pending, name, field);
    assert.ok(!seenCalls.has(pending.call_id), 'completed call returned as pending');
  }
  return {completed, result, expected, answer: null, outstanding: pending};
}


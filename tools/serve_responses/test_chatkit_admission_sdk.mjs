// Validate the SDK actor's saved result without contacting the service again.
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';

const [path, profile] = process.argv.slice(2);
assert.ok(path && ['primary', 'light'].includes(profile),
  'Usage: node test_chatkit_admission_sdk.mjs result.json primary|light');
const result = JSON.parse(readFileSync(path, 'utf8'));
assert.equal(result.sdk, '7.47.0');
const {turns} = result;
const rateNames = ['rate_first', 'rate_second', 'rate_after_window'];
const expectedNames = profile === 'primary' ? ['input', ...rateNames] : ['input'];
assert.deepEqual(Object.keys(turns).sort(), [...expectedNames].sort());
for (const name of expectedNames) {
  const turn = turns[name];
  assert.ok(turn.grant && turn.thread);
  assert.match(turn.wire, /^[a-f0-9]{64}$/);
  if (name === 'input' || name === 'rate_second') {
    const limited = name === 'rate_second';
    assert.deepEqual(turn.error, {
      type: 'error', code: 'custom', allow_retry: limited,
      message: limited ? "The client's rate limit has been reached." :
        "This turn exceeds the client's prompt token limit.",
    });
    assert.deepEqual(turn.answers, []);
  } else {
    assert.equal(turn.error, null);
    assert.deepEqual(turn.answers, ['42']);
  }
}
if (profile === 'primary') {
  const rateGrants = new Set(rateNames.map(name => turns[name].grant));
  assert.equal(rateGrants.size, 1);
  assert.ok(!rateGrants.has(turns.input.grant));
  assert.ok(result.elapsed_after_second_ms >= 60000);
}
assert.equal(result.chat.choice.finish_reason, 'stop');
assert.equal(result.chat.choice.message.content.trim(), '42');
assert.ok(!result.chat.choice.message.refusal);
const grants = [...new Set(expectedNames.map(name => turns[name].grant))].sort();
assert.deepEqual(result.retired.map(entry => entry.grant).sort(), grants);
for (const entry of result.retired) {
  assert.equal(entry.state, 'cancelled');
  assert.equal(entry.subsequent_http, 401);
}

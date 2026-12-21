import assert from 'node:assert/strict';
import {test} from 'node:test';
import {compactWindow} from './compact_client.mjs';
import {ResponseStreamProtocolError} from './stream_client.mjs';

test('invalid compact selectors fail before the SDK copy or transport', async () => {
  const client = {withOptions() { assert.fail('unexpected SDK copy'); }};
  for (const options of [null, [], {beta:'true'}, {multiAgent:0}, {multiAgent:null},
                         {multi_agent:true}, {headers:{}}, {maxRetries:2}]) {
    await assert.rejects(compactWindow(client, {}, options), TypeError);
  }
  for (const body of [[], null, 'input']) await assert.rejects(compactWindow(client, body), TypeError);
});

test('each compact selection reads one pending reply and rejects a partial window', async () => {
  for (const beta of [true, false]) for (const multiAgent of [true, false]) {
    let calls = 0, reads = 0;
    const body = {model:'m', input:[]}, signal = new AbortController().signal;
    const client = {withOptions(options) {
      assert.deepEqual(options, {maxRetries:0});
      return {baseURL:'https://q4t.invalid/v1', buildURL:path => 'https://q4t.invalid/v1' + path,
        request() { assert.fail('unexpected request'); },
        post(path, send) {
          calls++;
          assert.equal(path, '/responses/compact' + (beta ? '?beta=true' : ''));
          assert.equal(send.body, body);
          assert.equal(send.signal, signal);
          assert.deepEqual(send.headers, multiAgent ? {'OpenAI-Beta':'responses_multi_agent=v1'} : undefined);
          return {then() { assert.fail('lossy SDK decoding'); }, asResponse() {
            reads++;
            return Response.json({}, {status:206});
          }};
        }};
    }};
    await assert.rejects(compactWindow(client, body, {beta, multiAgent, signal}), ResponseStreamProtocolError);
    assert.deepEqual([calls, reads], [1, 1]);
  }
});

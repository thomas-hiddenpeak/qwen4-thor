import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { createRequire } from 'node:module';
import { join } from 'node:path';

const config = JSON.parse(readFileSync(0, 'utf8'));
const require = createRequire(join(config.sdk, 'package.json'));
const { OpenAI } = require(config.sdk);
const { ResponsesWS } = require(join(config.sdk, 'resources/responses/ws.js'));
const client = new OpenAI({ apiKey: 'fixture', baseURL: config.base, maxRetries: 0, timeout: 10000 });
const socket = new ResponsesWS(client);
const stream = socket.stream()[Symbol.asyncIterator]();
const events = [];
const timer = setTimeout(() => socket.close(), 20000);
try {
  for (;;) {
    const { done, value } = await stream.next();
    assert.ok(!done && value.type !== 'close');
    if (value.type === 'error') throw value.error;
    if (value.type === 'open') break;
    assert.equal(value.type, 'connecting');
  }
  for (const item of config.cases) {
    socket.send({type: 'response.create', model: 'fixture', stream_id: item.lane, input: 'read the test record'});
    let received = 0;
    while (received < item.count) {
      const { done, value } = await stream.next();
      assert.ok(!done && value.type !== 'close');
      if (value.type === 'error') throw value.error;
      if (value.type !== 'message') continue;
      const event = value.message;
      events.push(event);
      if (received === 0 && item.steer) {
        socket.send({type: 'response.steer', previous_response_id: event.response.id,
                     input: 'Return the supplied record.'});
      }
      if (event.type === 'response.steer.pending') {
        socket.send({type: 'response.create', model: 'fixture', stream_id: item.lane,
                     previous_response_id: event.steer.previous_response_id,
                     input: [{type: 'function_call_output', call_id: event.required_input[0].call_id,
                              output: config.answer}]});
      }
      received += 1;
    }
  }
  console.log(JSON.stringify({version: require(join(config.sdk, 'package.json')).version,
                              transport: true, official_generic_send: true, events}));
} finally {
  clearTimeout(timer);
  socket.close();
}

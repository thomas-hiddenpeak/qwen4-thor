// Warm the real model on a named Responses lane through the official Node SDK.
import assert from 'node:assert/strict';
import { readFileSync, writeFileSync } from 'node:fs';
import { createRequire } from 'node:module';
import { join } from 'node:path';

const config = JSON.parse(readFileSync(0, 'utf8'));
const require = createRequire(join(config.sdk, 'package.json'));
const { OpenAI } = require(config.sdk);
const { ResponsesWS } = require(join(config.sdk, 'resources/responses/ws.js'));
const client = new OpenAI({
  baseURL: config.base, apiKey: config.key, maxRetries: 0, timeout: 40000,
});
const socket = new ResponsesWS(client);
const events = [];
const timer = setTimeout(() => {
  process.exitCode = 1;
  socket.close();
}, 45000);

try {
  const stream = socket.stream();
  let sent = false;
  for await (const frame of stream) {
    if (frame.type === 'error') throw frame.error;
    if (frame.type === 'close') throw Error('Socket closed before the terminal response');
    if (frame.type === 'open' && !sent) {
      sent = true;
      socket.send({
        type: 'response.create', stream_id: 'node', model: 'qwen3.8-flash-next',
        generate: false, store: false, input: 'Warm the q4t project lookup context.',
      });
      continue;
    }
    if (frame.type !== 'message') continue;
    const event = frame.message;
    events.push(event);
    assert.equal(event.stream_id, 'node');
    if (['error', 'response.failed', 'response.incomplete'].includes(event.type)) {
      throw Error(JSON.stringify(event));
    }
    if (event.type === 'response.completed') {
      assert.deepEqual(event.response.output, []);
      assert.equal(event.response.usage.output_tokens, 0);
      assert.ok(event.response.usage.input_tokens > 0);
      break;
    }
  }
  assert.equal(events.at(-1)?.type, 'response.completed');
} finally {
  clearTimeout(timer);
  socket.close();
  writeFileSync(join(config.out, 'node-events.json'), JSON.stringify(events) + '\n');
}

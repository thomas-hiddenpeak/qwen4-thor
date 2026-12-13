import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { loadSdk } from '../../../tools/serve_protocol/sdk.mjs';
import { makeRequest, parseSseWire } from '../../../tools/examples/js/chat_client.mjs';

const [directory, version] = process.argv.slice(2);
const { OpenAI } = loadSdk(directory, version);
const fixtures = JSON.parse(readFileSync(0, 'utf8'));
const sent = [], projected = [];
let raw, stream, status;
const client = new OpenAI({
  apiKey: 'fixture', baseURL: 'https://fixture.invalid/v1', maxRetries: 0,
  fetch: async (url, init) => {
    assert.equal(new URL(url).pathname, '/v1/chat/completions');
    assert.equal(init.method, 'POST');
    sent.push(JSON.parse(init.body));
    return new Response(raw, { status, headers: {
      'Content-Type': stream ? 'text/event-stream' : 'application/json',
    } });
  },
});

for (const row of fixtures.rows) {
  ({ raw, stream } = row);
  status = 200;
  const model = row.model;
  const result = await client.chat.completions.create({ model, stream,
    messages: row.prefix.length ? row.prefix : [fixtures.user] });
  let messages;
  if (stream) {
    const choices = [];
    for await (const chunk of result) choices.push(...chunk.choices);
    const msg = parseSseWire(Buffer.from(raw)).result.message;
    assert.equal(choices.map(c => c.delta.audio?.data ?? '').join(''), msg.audio.data);
    assert.equal(choices.at(-1).finish_reason, 'stop');
    messages = [msg];
  } else {
    messages = result.choices.map(c => c.message);
  }
  assert.equal(messages.length, row.expected.length);
  for (const [i, msg] of messages.entries()) {
    assert.deepEqual(msg, row.expected[i].message);
    const request = makeRequest([...row.prefix, msg, fixtures.user], { stream: false });
    stream = false;
    for (status of row.key === '07/stored-audio' ? [200, 404] : [404]) {
      raw = status === 200 ? fixtures.reply : fixtures.missing;
      const reply = client.chat.completions.create({ model, messages: request.messages });
      if (status === 200)
        assert.equal((await reply).choices[0].message.content, msg.audio.transcript);
      else
        await assert.rejects(reply, { status, code: 'audio_not_found', param: 'messages[0].audio.id' });
      assert.deepEqual(sent.at(-1).messages, row.expected[i].projected);
    }
    projected.push(msg.audio.id);
  }
}
assert.equal(sent.length, 12);
console.log(JSON.stringify({ sdk: 'node-' + version, responses: 5, projected, history: 200, missing: 404,
  requests: sent.length }));

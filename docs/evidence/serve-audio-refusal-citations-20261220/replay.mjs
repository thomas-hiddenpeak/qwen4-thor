import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {gunzipSync} from 'node:zlib';
import {loadSdk} from '../../../tools/serve_protocol/sdk.mjs';
import {parseJsonWire, parseSseWire, restoreStoredMessages} from '../../../tools/examples/js/chat_client.mjs';

const {wire} = JSON.parse(gunzipSync(readFileSync(new URL('https.json.gz', import.meta.url))));
const {OpenAI, version} = loadSdk(process.argv[2], process.argv[3]);
const sent = [], calls = [];
let turn, raw, reply, media;
const client = new OpenAI({
  apiKey: 'fixture', baseURL: 'https://fixture.invalid/v1', maxRetries: 0,
  fetch: async (input, init) => {
    if (String(input).startsWith('data:')) return fetch(input, init);
    const req = new Request(input, init);
    const url = 'https://fixture.invalid/v1/chat/completions';
    calls.push(req.method);
    if (req.method === 'GET') {
      assert.equal(req.url, url + '/' + turn.id + '/messages');
      return new Response(raw, {headers: {'Content-Type': 'application/json'}});
    }
    assert.equal(req.method, 'POST');
    assert.equal(req.url, url);
    sent.push(await req.json());
    return new Response(reply, {headers: {'Content-Type': media}});
  }
});
for (const [tag, name] of [['short','short_json'], ['long','long_sse']]) {
  raw = wire[tag + '_messages.wire'];
  reply = wire[name + '.wire'];
  const stream = tag === 'long';
  media = stream ? 'text/event-stream' : 'application/json';
  turn = (stream ? parseSseWire : parseJsonWire)(Buffer.from(reply)).result;
  const api = client.chat.completions;
  const page = await api.messages.list(turn.id);
  const body = JSON.parse(wire[name + '.request']);
  assert.deepEqual(page.data, JSON.parse(raw).data);
  body.messages = restoreStoredMessages(turn.id, [JSON.parse(raw)], {expectedCount: 2});
  const response = await api.create(body);
  if (stream) {
    const events = [];
    for await (const item of response) events.push(item);
    assert.deepEqual(events, reply.split(/\r?\n/).filter(s => s.startsWith('data:') &&
      !s.includes('[DONE]')).map(s => JSON.parse(s.slice(5))));
  } else assert.deepEqual(response, JSON.parse(reply));
}
console.log(JSON.stringify({tag:'node-' + version, calls, sent}));

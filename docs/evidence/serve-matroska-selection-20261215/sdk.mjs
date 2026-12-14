import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { gunzipSync } from 'node:zlib';
import { loadSdk } from '../../../tools/serve_protocol/sdk.mjs';

const [dir, version] = process.argv.slice(2);
const { OpenAI } = loadSdk(dir, version);
const read = name => readFileSync(new URL(name, import.meta.url));
const raw = JSON.parse(gunzipSync(read('http.json.gz')));
const bodies = JSON.parse(gunzipSync(read('requests.json.gz')));
const result = JSON.parse(read('result.json')).business;
const clip = read('../../../tests/fixtures/file_video/default-second.mkv');
const labels = ['upload', 'duplicate_number', 'disabled_all', 'h264_response', 'vp9_stream', 'foreign', 'stored'];
const seen = [];
function client(apiKey) {
  return new OpenAI({ apiKey, baseURL: 'https://fixture.invalid/v1', maxRetries: 0,
    fetch: async (url, init) => {
      const name = labels[seen.length];
      const receipt = result.requests[name];
      assert.equal(new URL(url).pathname, '/v1' + receipt.path);
      assert.equal(init.method, receipt.method);
      assert.equal(new Headers(init.headers).get('authorization'), 'Bearer ' + receipt.tenant);
      if (name === 'upload') {
        const file = init.body.get('file');
        assert.equal(file.name, 'clip.mkv');
        assert.equal(file.type, 'video/matroska');
        assert.deepEqual(Buffer.from(await file.arrayBuffer()), clip);
        assert.equal(init.body.get('purpose'), 'user_data');
      } else if (bodies[name] !== null) {
        assert.deepEqual(JSON.parse(init.body), bodies[name]);
      }
      seen.push(name);
      return new Response(raw[name], { status: receipt.status, headers: { 'content-type': receipt.content_type } });
    } });
}
const sdk = client('alpha');
const upload = await sdk.files.create({ file: new File([clip], 'clip.mkv', { type: 'video/matroska' }), purpose: 'user_data' });
assert.equal(upload.id, result.file_id);
assert.equal(upload.bytes, clip.length);
for (const label of ['duplicate_number', 'disabled_all']) {
  await assert.rejects(sdk.responses.create(bodies[label]), { status: 400, code: 'invalid_file_video' });
}
const direct = await sdk.responses.create(bodies.h264_response);
const events = [];
for await (const event of await sdk.responses.create(bodies.vp9_stream)) events.push(event);
assert.equal(events.length, result.events);
assert.deepEqual(events.map(e => e.sequence_number), events.map((_, i) => i));
assert.equal(events.at(-1).type, 'response.completed');
const live = events.at(-1).response;
await assert.rejects(client('beta').responses.retrieve(live.id), { status: 404, code: 'object_not_found' });
const stored = await sdk.responses.retrieve(live.id);
assert.equal(stored.id, live.id);
assert.equal(live.id, result.stored_id);
assert.notEqual(direct.id, live.id);
const text = events.filter(e => e.type === 'response.output_text.delta').map(e => e.delta).join('');
assert.deepEqual(JSON.parse(direct.output_text), result.answer);
for (const value of [stored.output_text, text]) assert.deepEqual(JSON.parse(value), result.reverse_answer);
assert.equal(direct.usage.input_tokens, result.counts.h264);
assert.equal(live.usage.input_tokens, result.counts.vp9);
assert.equal(stored.usage.input_tokens, result.counts.vp9);
assert.deepEqual(seen, labels);
console.log(JSON.stringify({ sdk: 'node-' + version, seen, events: events.length, direct: JSON.parse(direct.output_text), answer: JSON.parse(text), stored: stored.id }));

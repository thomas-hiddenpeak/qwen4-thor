import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {loadSdk} from '../../../tools/serve_protocol/sdk.mjs';

const [directory, version] = process.argv.slice(2);
const {OpenAI} = loadSdk(directory, version);
const {url, owner, tag} = JSON.parse(readFileSync(0, 'utf8'));
const events = [], seen = new Set();
const client = new OpenAI({
  baseURL:url, apiKey:owner, maxRetries:1, timeout:8000,
  fetch: async (input, init) => {
    if (new URL(input).protocol === 'data:') return fetch(input, init);
    const req = new Request(input, init);
    const key = req.headers.get('Idempotency-Key');
    assert.ok(key);
    const response = await fetch(req);
    const result = await response.clone().json();
    assert.equal(response.status, 200, JSON.stringify(result));
    events.push({key, path:new URL(input).pathname, query:new URL(input).search.slice(1),
                 retry:req.headers.get('X-Stainless-Retry-Count'), id:result.id,
                 media:req.headers.get('content-type')});
    if (!seen.has(key)) {
      seen.add(key);
      await response.arrayBuffer();
      throw new Error('Simulated loss after commit');
    }
    return response;
  }
});
const payload = Buffer.from('four\0two\n');
let ids;
for (const lookup of [false, true]) {
  const opts = action => ({headers:{'Idempotency-Key':tag+'-'+action},
                           query:lookup ? {q4t_replay_only:'true'} : {}});
  const file = await client.files.create({purpose:'user_data',
      file:new File([payload], 'answer.txt', {type:'text/plain'})}, opts('file'));
  const upload = await client.uploads.create({purpose:'user_data', filename:'answer.txt',
      mime_type:'text/plain', bytes:payload.byteLength}, opts('upload'));
  const part = await client.uploads.parts.create(upload.id, {data:new File([payload], 'blob')}, opts('part'));
  assert.equal(part.upload_id, upload.id);
  assert.equal(upload.bytes, payload.byteLength);
  assert.equal(file.bytes, payload.byteLength);
  const values = [file.id, upload.id, part.id];
  if (lookup) assert.deepEqual(values, ids);
  ids = values;
}
console.log(JSON.stringify({version, events, ids}));

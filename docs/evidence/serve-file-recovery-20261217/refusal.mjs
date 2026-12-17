import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {loadSdk} from '../../../tools/serve_protocol/sdk.mjs';

const [directory, version] = process.argv.slice(2);
const {OpenAI} = loadSdk(directory, version);
const {url, owner, id} = JSON.parse(readFileSync(0, 'utf8'));
const events = [];
const client = new OpenAI({
  baseURL:url, apiKey:owner, maxRetries:2, timeout:8000,
  fetch: async (input, init) => {
    if (new URL(input).protocol === 'data:') return fetch(input, init);
    const response = await fetch(input, init);
    events.push({status:response.status, path:new URL(input).pathname,
                 retry:new Headers(init.headers).get('X-Stainless-Retry-Count'),
                 should_retry:response.headers.get('X-Should-Retry')});
    return response;
  }
});
const opts = {headers:{'Idempotency-Key':'original'}};
const file = () => new File(['xxx'], 'a.txt', {type:'text/plain'});
for (const call of [
  () => client.files.create({purpose:'user_data', file:file()}, opts),
  () => client.uploads.create({purpose:'user_data', filename:'a.txt', mime_type:'text/plain', bytes:4}, opts),
  () => client.uploads.parts.create(id, {data:file()}, opts),
  () => client.files.create({purpose:'user_data', file:file()},
           {headers:{'Idempotency-Key':'missing'}, query:{q4t_replay_only:'true'}})
]) {
  await assert.rejects(call, error => {
    events.at(-1).error = error.error.code;
    return error.status === 409;
  });
}
assert.equal(events.length, 4);
console.log(JSON.stringify({version, events}));

import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {loadSdk} from '../../../tools/serve_protocol/sdk.mjs';

const [directory, version] = process.argv.slice(2);
const {OpenAI} = loadSdk(directory, version);
const {url, owner, other, body, done} = JSON.parse(readFileSync(0, 'utf8'));
let calls = 0;
const lookup = apiKey => new OpenAI({
  baseURL:url, apiKey, maxRetries:0, timeout:8000,
  fetch: async (input, init) => {
    if (new URL(input).protocol === 'data:') return fetch(input, init);
    assert.equal(init.method, 'POST');
    assert.equal(new URL(input).pathname, '/receipt/v1/batches');
    assert.equal(new Headers(init.headers).get('Idempotency-Key'), 'sample');
    assert.deepEqual(JSON.parse(init.body), {...body, q4t_replay_only:true});
    calls++;
    return fetch(input, init);
  }
}).batches.create({...body, q4t_replay_only:true}, {headers:{'Idempotency-Key':'sample'}});
assert.deepEqual(await lookup(owner), done);
await assert.rejects(lookup(other), e => e.status === 409 && e.error.code === 'stored_write_outcome_unknown');
assert.equal(calls, 2);
console.log(JSON.stringify({version, calls, batch:done.id, foreign:409}));

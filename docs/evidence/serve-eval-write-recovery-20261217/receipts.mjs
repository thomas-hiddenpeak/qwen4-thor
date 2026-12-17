import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {pathToFileURL} from 'node:url';
import {loadSdk} from '../../../tools/serve_protocol/sdk.mjs';

const [directory, version, bundle] = process.argv.slice(2);
const {recoverEvalWrite} = await import(pathToFileURL(bundle + '/tools/serve_responses/eval_client.mjs'));
const {OpenAI} = loadSdk(directory, version);
const {capabilities, rows} = JSON.parse(readFileSync(0, 'utf8'));
const seen = [], results = {};
for (const row of rows) {
  const api = new OpenAI({apiKey: 'fixture', baseURL: 'https://offline.invalid/v1',
    fetch: async (input, init) => {
      if (new URL(input).protocol === 'data:') return fetch(input, init);
      assert.equal(init.method, 'POST');
      assert.equal(new URL(input).pathname, row.target);
      assert.equal(new Headers(init.headers).get('Idempotency-Key'), row.key);
      assert.deepEqual(JSON.parse(init.body), {...row.body, q4t_replay_only: true});
      seen.push(row.name);
      return Response.json(row.reply, {status: row.status});
    }});
  const request = recoverEvalWrite(api, row.target, row.body, {key: row.key, capabilities});
  if (row.status === 200) {
    assert.deepEqual(await request, row.reply);
    results[row.name] = [row.reply.id];
  } else {
    assert.equal(row.status, 409);
    await assert.rejects(request, e => e.status === 409 && e.error.code === row.reply.error.code);
    results[row.name] = [row.reply.error.code];
  }
}
assert.deepEqual(seen, rows.map(r => r.name));
console.log(JSON.stringify({version, calls: seen.length, results}));

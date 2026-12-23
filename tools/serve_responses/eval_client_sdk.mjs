// Replay the captured Evals objects through an explicitly selected Node SDK.
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {loadSdk} from '../serve_protocol/sdk.mjs';

const [directory, version] = process.argv.slice(2);
const {OpenAI} = loadSdk(directory, version);
const fixture = new URL('../../tests/fixtures/eval_score_reader_records.json', import.meta.url);
const {runs, output_items: items} = JSON.parse(readFileSync(fixture, 'utf8'));
const resources = new Map();
for (const run of runs) {
  const path = `/v1/evals/${run.eval_id}/runs/${run.id}`;
  resources.set(path, run);
  const data = items.filter(item => item.run_id === run.id);
  resources.set(path + '/output_items', {object: 'list', data, has_more: false,
    first_id: data[0].id, last_id: data.at(-1).id});
  for (const item of data) resources.set(path + '/output_items/' + item.id, item);
}
const seen = new Set();
const client = new OpenAI({apiKey: 'offline', baseURL: 'http://localhost/v1', maxRetries: 0,
  fetch: async (url, init) => {
    const path = new URL(url).pathname;
    assert.equal(init.method, 'GET');
    assert.ok(resources.has(path) && !seen.has(path));
    seen.add(path);
    return Response.json(resources.get(path));
  }});
for (const run of runs) {
  const api = client.evals.runs;
  const options = {eval_id: run.eval_id};
  assert.deepEqual(await api.retrieve(run.id, options), run);
  const page = await api.outputItems.list(run.id, options);
  assert.deepEqual(page.data, items.filter(item => item.run_id === run.id));
  for (const item of page.data) {
    assert.deepEqual(await api.outputItems.retrieve(item.id, {...options, run_id: run.id}), item);
  }
}
assert.equal(seen.size, resources.size);
console.log(JSON.stringify({version, requests: seen.size, runs: runs.length, items: items.length}));

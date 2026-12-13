import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import { pathToFileURL } from 'node:url';

const plan = JSON.parse(readFileSync(0, 'utf8'));
const { default: OpenAI } = await import(pathToFileURL(join(plan.sdk, 'index.mjs')));
const { readResponseTerminal, ResponseStreamCursor } = await import(pathToFileURL(plan.reader));
const version = JSON.parse(readFileSync(join(plan.sdk, 'package.json'), 'utf8')).version;
assert.equal(version, plan.version);
const requests = [];
function client(apiKey) {
  return new OpenAI({
    apiKey, baseURL: plan.base, maxRetries: 0, timeout: 8000,
    fetch: async (url, init) => {
      const response = await fetch(url, init);
      const target = new URL(url);
      requests.push({ path: target.pathname + target.search, status: response.status });
      return response;
    },
  });
}

const owner = client('cpu-a');
const peer = client('cpu-b');
const retrieve = (after, api = owner) => api.responses.retrieve(plan.id, {
  stream: true, include_obfuscation: false, starting_after: after,
});
const full = [];
for await (const event of await retrieve()) full.push(event);
assert.equal(full.length, plan.count);
const final = full.length - 1;
const middle = full.findIndex(event => event.type === 'response.output_text.delta');
assert.ok(middle > 0 && middle < final - 1);
const cursor = new ResponseStreamCursor();
const interrupted = new Error('consumer interrupted');
const prefix = [];
async function* cut() {
  for await (const event of await retrieve()) {
    prefix.push(event);
    yield event;
    if (event.sequence_number === middle) throw interrupted;
  }
}
await assert.rejects(readResponseTerminal(cut(), { cursor }), error => error === interrupted);
assert.equal(cursor.response_id, plan.id);
assert.equal(cursor.sequence_number, middle);
assert.deepEqual(prefix, full.slice(0, middle + 1));

const suffixes = [];
for (const after of [middle, final - 1, final]) {
  const checkpoint = after === middle ? cursor : new ResponseStreamCursor(plan.id, after);
  const seen = [];
  const lookups = [];
  async function* receive() {
    for await (const event of await retrieve(after)) {
      seen.push(event);
      yield event;
    }
  }
  const result = await readResponseTerminal(receive(), {
    cursor: checkpoint,
    retrieveStored: id => {
      lookups.push(id);
      return owner.responses.retrieve(id);
    },
  });
  assert.deepEqual(seen, full.slice(after + 1));
  assert.deepEqual(lookups, after === final ? [plan.id] : []);
  assert.equal(checkpoint.sequence_number, final);
  assert.equal(checkpoint.response_id, plan.id);
  assert.equal(result.id, plan.id);
  assert.equal(result.previous_response_id, plan.parent);
  assert.equal(result.status, 'completed');
  assert.deepEqual(result.output, full.at(-1).response.output);
  suffixes.push({ after, events: seen, lookups, terminal: result.status });
}

const page = await owner.responses.inputItems.list(plan.id, { order: 'asc', limit: 100 });
const calls = page.data.filter(row => row.type === 'function_call');
const results = page.data.filter(row => row.type === 'function_call_output');
assert.ok(calls.every(row => row.name === 'read_panel'));
assert.deepEqual(calls.map(row => row.call_id), plan.calls);
assert.deepEqual(results.map(row => row.call_id), plan.submitted);
await assert.rejects(retrieve(final + 1), error => error.status === 400 && error.param === 'starting_after');
await assert.rejects(retrieve(middle, peer), error => error.status === 404);
process.stdout.write(JSON.stringify({
  version, id: plan.id, full, prefix: prefix.map(e => e.sequence_number), suffixes,
  calls: calls.map(row => row.call_id), submitted: results.map(row => row.call_id), requests,
}));

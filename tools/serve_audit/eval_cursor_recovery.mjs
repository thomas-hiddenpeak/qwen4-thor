// Resume the original three Node SDK iterators after the private gateway changes.
import assert from 'node:assert/strict';
import {createInterface} from 'node:readline';
import {loadSdk} from '../serve_protocol/sdk.mjs';
import {iterEvalPages, readEvalResource} from '../serve_responses/eval_client.mjs';

const input = createInterface({input: process.stdin, crlfDelay: Infinity})[Symbol.asyncIterator]();
const config = JSON.parse((await input.next()).value);
const {OpenAI, version} = loadSdk(process.argv[2], config.version);
assert.equal(new URL(config.base).hostname, '127.0.0.1');
let calls = [];
const makeClient = key => new OpenAI({apiKey: key, baseURL: config.base, maxRetries: 0, timeout: 30000,
  fetch: async (input, init) => {
    const req = new Request(input, init);
    const url = new URL(req.url);
    if (url.href === 'data:,') return fetch(req);
    assert.equal(url.origin, new URL(config.base).origin);
    const response = await fetch(req);
    calls.push({method: req.method, path: url.pathname, query: url.search.slice(1), status: response.status,
      id: response.headers.get('x-request-id'), reply: await response.clone().json()});
    return response;
  }});
function emit(phase) {
  console.log(JSON.stringify({phase, sdk: 'node-' + version, pid: process.pid, calls}));
  calls = [];
}
const owner = makeClient(config.owner), peer = makeClient(config.peer);
const eid = config.eval_id, rid = config.run_id;
const defs = owner.evals, runs = defs.runs, items = runs.outputItems;
const pages = [
  iterEvalPages('eval', after => defs.list({limit: 1, order: 'asc', after})),
  iterEvalPages('eval.run', after => runs.list(eid, {limit: 2, status: 'completed', order: 'asc', after})),
  iterEvalPages('eval.run.output_item', after => items.list(rid, {eval_id: eid, limit: 2, order: 'asc', after})),
];
for (const next of pages) {
  const {value} = await next.next();
  assert.equal(value.has_more, true);
  assert.deepEqual(value, calls.at(-1).reply);
}
emit('primary');
assert.equal((await input.next()).value, 'resume');
let last;
for (const next of pages) {
  const {value} = await next.next();
  assert.equal(value.has_more, false);
  assert.deepEqual(value, calls.at(-1).reply);
  assert.equal((await next.next()).done, true);
  last = value.data.at(-1);
}
const item = await readEvalResource('eval.run.output_item', items.retrieve(last.id, {eval_id: eid, run_id: rid}));
assert.deepEqual(item, last);
await assert.rejects(readEvalResource('eval.run', peer.evals.runs.retrieve(rid, {eval_id: eid})),
  error => error instanceof OpenAI.NotFoundError && error.code === 'object_not_found');
assert.equal(config.independent_chat, false);
emit('fallback');

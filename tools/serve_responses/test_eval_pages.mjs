// Reuse the actual Evals objects and cursors observed for this named SDK version.
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {loadSdk} from '../serve_protocol/sdk.mjs';
import {iterEvalPages, readEvalPage, readEvalResource} from './eval_client.mjs';

const [directory = process.env.Q4T_NODE_SDK_DIR, version = '7.47.0'] = process.argv.slice(2);
const {OpenAI} = loadSdk(directory, version);
const source = new URL('../../docs/evidence/serve-evals-20261125/issued-six-sdk-wire.json', import.meta.url);
const rows = JSON.parse(readFileSync(source))['node-' + version].requests;
const pages = rows.filter(r => r.path.endsWith('/output_items'));
const definition = rows.find(r => r.path === '/v1/evals' && r.method === 'POST');
const run = rows.find(r => r.path.endsWith('/runs') && r.method === 'POST');
const item = pages[0].reply.data[0];
const opts = {eval_id: item.eval_id, limit: 1};
let sent = 0;

function actor(responses) {
  let index = 0;
  return new OpenAI({apiKey: 'offline', baseURL: 'http://localhost/v1', fetch: async (input, init) => {
    const url = new URL(input);
    if (url.protocol === 'data:') return fetch(input, init);
    const row = responses[index++];
    assert.ok(row, 'Unexpected additional SDK request');
    assert.equal(init.method, row.method);
    assert.equal(url.pathname, row.path);
    assert.deepEqual([...url.searchParams].sort(), [...new URLSearchParams(row.query)].sort());
    sent++;
    return Response.json(row.reply, {status: row.status});
  }});
}

const api = actor(pages).evals.runs.outputItems;
const actual = [];
for await (const page of iterEvalPages('eval.run.output_item', after => api.list(item.run_id, {...opts, after}))) {
  actual.push(page);
}
assert.deepEqual(actual, pages.map(r => r.reply));
const create = (row, type) => type === 'eval' ? actor([row]).evals.create({}) :
  actor([row]).evals.runs.create(item.eval_id, {});
for (const [row, kind] of [[definition, 'eval'], [run, 'eval.run']]) {
  assert.deepEqual(await readEvalResource(kind, create(row, kind)), row.reply);
  const noMetadata = structuredClone(row.reply);
  delete noMetadata.metadata;
  for (const reply of [noMetadata, {...row.reply, metadata: {revision: 702}}]) {
    const before = sent;
    await assert.rejects(readEvalResource(kind, create({...row, reply}, kind)), /metadata/);
    assert.equal(sent - before, 1); // Invalid successful POST bodies must never trigger another write.
  }
}
const start = pages[0];
const read = reply => readEvalPage('eval.run.output_item',
  actor([{...start, reply}]).evals.runs.outputItems.list(item.run_id, opts));
const empty = {object: 'list', data: [], first_id: '', last_id: '', has_more: false};
assert.deepEqual(await read(empty), empty);
const invalid = Object.keys(empty).map(key => {
  const body = {...start.reply};
  delete body[key];
  return body;
});
invalid.push({...start.reply, object: 'eval'}, {...start.reply, last_id: 'wrong'},
  {...start.reply, has_more: 'false'}, {...empty, has_more: true},
  {...start.reply, data: [{...item, sample: {...item.sample, error: {code: 'x'}}}]});
for (const body of invalid) await assert.rejects(read(body), TypeError);

const repeated = actor([start, {...pages[1], reply: {...start.reply, has_more: false}}]).evals.runs.outputItems;
const next = iterEvalPages('eval.run.output_item', after => repeated.list(item.run_id, {...opts, after}));
await next.next();
await assert.rejects(next.next(), /last_id/);
const missing = rows.find(r => r.status === 404 && r.path.endsWith(item.eval_id));
await assert.rejects(readEvalResource('eval', actor([missing]).evals.retrieve(item.eval_id)), OpenAI.NotFoundError);
console.log(JSON.stringify({version, calls: sent, verified_pages: actual.length,
  malformed_pages: invalid.length, malformed_posts: 4, repeated_cursor: true, foreign_status: 404}));

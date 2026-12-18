// Exercise the published required fields through the official SDK's named methods.
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {gunzipSync} from 'node:zlib';
import {loadSdk} from '../serve_protocol/sdk.mjs';
import {readEvalPage, readEvalResource} from './eval_client.mjs';

const [directory = process.env.Q4T_NODE_SDK_DIR, version = '7.47.0'] = process.argv.slice(2);
const {OpenAI} = loadSdk(directory, version);
const fixtures = new URL('../../tests/fixtures/eval_required_response_fields.json', import.meta.url);
const {required} = JSON.parse(readFileSync(fixtures));
const wire = new URL('../../docs/evidence/serve-evals-20261125/issued-six-sdk-wire.json', import.meta.url);
const captured = JSON.parse(readFileSync(wire))['node-' + version].requests;
const kinds = Object.keys(required);
const rows = Object.fromEntries(kinds.map(kind => [
  kind, captured.find(r => r.method === 'GET' && r.status === 200 && r.reply.object === kind),
]));
const page = captured.find(r => r.method === 'GET' && r.path.endsWith('/output_items'));
let requests = 0;
function clientFor(row, value) {
  return new OpenAI({apiKey: 'offline', baseURL: 'http://capture.invalid/v1', maxRetries: 0,
    fetch: async (input, init) => {
      assert.equal(init.method, row.method);
      const url = new URL(input);
      assert.equal(url.pathname, row.path);
      assert.deepEqual([...url.searchParams].sort(), [...new URLSearchParams(row.query)].sort());
      ++requests;
      return Response.json(value);
    }});
}

function get(kind, value) {
  const row = rows[kind];
  const api = clientFor(row, value).evals;
  const {id, eval_id, run_id} = row.reply;
  if (kind === 'eval') return readEvalResource(kind, api.retrieve(id));
  if (kind === 'eval.run') return readEvalResource(kind, api.runs.retrieve(id, {eval_id}));
  return readEvalResource(kind, api.runs.outputItems.retrieve(id, {eval_id, run_id}));
}

const query = new URLSearchParams(page.query);
const {eval_id, run_id} = page.reply.data[0];
function getPage(item) {
  const body = {...page.reply, data: [item]};
  const request = clientFor(page, body).evals.runs.outputItems.list(
    run_id, {eval_id, limit: Number(query.get('limit'))});
  return readEvalPage('eval.run.output_item', request);
}

let missing = 0;
for (const kind of kinds) {
  const original = rows[kind].reply;
  assert.deepEqual(await get(kind, original), original);
  for (const key of required[kind]) {
    const reduced = {...original};
    delete reduced[key];
    await assert.rejects(get(kind, reduced), TypeError, kind + '.' + key);
    ++missing;
  }
}
assert.equal(missing, 31);

const item = rows['eval.run.output_item'].reply;
const run = rows['eval.run'].reply;
const pathError = path => error => error instanceof TypeError &&
  error.message === 'Invalid Evals response field ' + path;
const invalidItems = [
  [{...item, status:'other'}, 'status'],
  [{...item, datasource_item_id: '0'}, 'datasource_item_id'],
  [{...item, created_at: 1.5}, 'created_at'],
  [{...item, datasource_item: []}, 'datasource_item'],
  [{...item, results: {}}, 'results'],
  [{...item, results: [null]}, 'results[0]'],
  [{...item, results: [{name: 'model', score: '1', passed: true}]}, 'results[0].score'],
  [{...item, results: [{name: 'model', score: 1, passed: 1}]}, 'results[0].passed'],
  [{...item, results: [{name: 'model', score: 1, passed: true, sample: []}]}, 'results[0].sample'],
  [{...item, sample: {...item.sample, top_p: '1'}}, 'sample.top_p'],
  [{...item, sample: {...item.sample, usage: {}}}, 'sample.usage.prompt_tokens'],
  [{...item, sample: {...item.sample, input: [{role: 'user'}]}}, 'sample.input[0].content'],
  [{...item, sample: {...item.sample, output: [{role: 2}]}}, 'sample.output[0].role'],
];
for (const [candidate, path] of invalidItems) {
  await assert.rejects(get('eval.run.output_item', candidate), pathError(path));
  await assert.rejects(getPage(candidate), pathError(path));
}
const embed = {model_name:'embedding', invocation_count:2, prompt_tokens:17,
  cached_tokens:17, completion_tokens:0, total_tokens:17};
const sample = {...embed, model_name:'sample', completion_tokens:1, total_tokens:18};
for (const usage of [[], [sample, embed], [{...embed, future_field:true}]]) {
  const mixed = {...run, per_model_usage:usage};
  assert.deepEqual(await get('eval.run', mixed), mixed);
}
const invalidRuns = [
  [{...run, status:'other'}, 'status'],
  [{...run, per_model_usage:[sample, sample]}, 'per_model_usage[1].model_name'],
  [{...run, per_model_usage:[{...embed, run_model_name:'other'}]}, 'per_model_usage[0].model_name'],
  [{...run, per_model_usage:[{...embed, model_name:''}]}, 'per_model_usage[0].model_name'],
  [{...run, per_model_usage:[sample, {...embed, cached_tokens:18}]}, 'per_model_usage[1].cached_tokens'],
  [{...run, per_model_usage:[{...embed, total_tokens:16}]}, 'per_model_usage[0].total_tokens'],
  ...[0, -1, true, '1', 2**53].map(invocation_count => [
    {...run, per_model_usage:[{...embed, invocation_count}]}, 'per_model_usage[0].invocation_count']),
  [{...run, data_source: []}, 'data_source'],
  [{...run, result_counts: {...run.result_counts, total: '3'}}, 'result_counts.total'],
  [{...run, per_model_usage: [null]}, 'per_model_usage[0]'],
  [{...run, per_model_usage: [{model_name: 'model'}]}, 'per_model_usage[0].invocation_count'],
  [{...run, per_testing_criteria_results: [{testing_criteria: 'labels', passed: 2}]},
    'per_testing_criteria_results[0].failed'],
];
for (const [candidate, path] of invalidRuns) {
  await assert.rejects(get('eval.run', candidate), pathError(path));
}
const nullable = {...run, model: null, name: null, metadata: null, error: null,
  per_model_usage: null, per_testing_criteria_results: null, future_field: {rev: '704'}};
assert.deepEqual(await get('eval.run', nullable), nullable);
const future = {...item, status: 'fail', future_field: ['extension'], results: [
  {name: 'model', passed: false, score: 0, sample: null, new_metric: 2.5}],
  sample: {...item.sample, output: [{}]}};
assert.deepEqual((await getPage(future)).data, [future]);
await assert.rejects(getPage({...future, status: 'pass'}), pathError('status'));
await assert.rejects(get('eval.run.output_item', {...item, status: 'fail'}), pathError('status'));
await assert.rejects(getPage({...item, status: 'error', sample: {...item.sample, error: null}}),
                     pathError('sample.error'));
const partial = {...item, status: 'error',
                 sample: {...item.sample, error: {code: 'invalid_request', message: 'Missing input'}}};
assert.deepEqual((await getPage(partial)).data, [partial]);
const counts = {total: 1, passed: 0, failed: 1, errored: 0};
const criterion = {testing_criteria: 'check', passed: 1, failed: 0};
await assert.rejects(get('eval.run', {...run, result_counts: {...counts, total: 2}}),
                     pathError('result_counts'));
await assert.rejects(get('eval.run', {...run, result_counts: counts,
                                      per_testing_criteria_results: [criterion]}),
                     pathError('per_testing_criteria_results'));
const incomplete = {...run, result_counts: {...counts, failed: 0, errored: 1},
  per_testing_criteria_results: [criterion, {...criterion, passed: 0}]};
assert.deepEqual(await get('eval.run', incomplete), incomplete);
// Recheck original pages and resources, including running, failed and completed runs.
function* responses(entry) {
  if (entry === null || typeof entry !== 'object') return;
  if (entry.path && entry.method && 'status' in entry && 'reply' in entry) {
    yield entry;
  } else {
    for (const child of Object.values(entry)) yield* responses(child);
  }
}

function distinctKey(kind, page, value) {
  return JSON.stringify([kind, page, value], (_, v) => {
    if (v === null || typeof v !== 'object' || Array.isArray(v)) return v;
    return Object.fromEntries(Object.keys(v).sort().map(key => [key, v[key]]));
  });
}

const files = [
  'serve-eval-client-contract-20261207/wire.json.gz',
  'serve-eval-label-selection-20261207/capacity-wire.json.gz',
  'serve-eval-label-selection-20261207/eval-label-retained-switch-wire.json.gz',
];
const seen = new Set();
let sourceResponses = 0;
for (const filename of files) {
  const path = new URL('../../docs/evidence/' + filename, import.meta.url);
  const capture = JSON.parse(gunzipSync(readFileSync(path)));
  for (const row of responses(capture)) {
    if (row.status < 200 || row.status >= 300 || !row.path.startsWith('/v1/evals')) continue;
    const page = row.reply?.object === 'list';
    let kind = row.reply?.object;
    if (page && row.path.endsWith('/output_items')) kind = 'eval.run.output_item';
    else if (page && row.path.endsWith('/runs')) kind = 'eval.run';
    else if (page && row.path === '/v1/evals') kind = 'eval';
    if (!kinds.includes(kind)) continue;
    ++sourceResponses;
    const key = distinctKey(kind, page, row.reply);
    if (seen.has(key)) continue;
    seen.add(key);
    const target = row.path.slice('/v1'.length) + (row.query ? '?' + row.query : '');
    const request = clientFor(row, row.reply).request({method: row.method.toLowerCase(), path: target});
    const value = await (page ? readEvalPage : readEvalResource)(kind, request);
    assert.deepEqual(value, row.reply);
  }
}
assert.equal(sourceResponses, 175);
assert.equal(seen.size, 99);
console.log(JSON.stringify({version, requests, required_fields: missing,
  nested_item_cases: invalidItems.length, nested_run_cases: invalidRuns.length,
  valid_extended_or_nullable_cases: 2, source_responses: sourceResponses, distinct_bodies: seen.size}));

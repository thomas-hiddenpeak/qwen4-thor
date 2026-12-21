// Reuse the actual Evals objects and cursors observed for this named SDK version.
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {loadSdk} from '../serve_protocol/sdk.mjs';
import {iterEvalPages, readEvalPage, readEvalResource, recoverEvalWrite} from './eval_client.mjs';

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
    if (row.lookup) {
      assert.equal(init.redirect, 'error');
      assert.equal(new Headers(init.headers).get('Idempotency-Key'), 'original-1');
      assert.deepEqual(JSON.parse(init.body), {name: 'first', q4t_replay_only: true});
    }
    assert.deepEqual([...url.searchParams].sort(), [...new URLSearchParams(row.query)].sort());
    sent++;
    if (row.raw) return new Response(row.raw, {status: row.status, headers: {'content-type':'application/json'}});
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

const fixture = new URL('../../tests/fixtures/eval_score_reader_records.json', import.meta.url);
const {runs, output_items: [a, b, c, d]} = JSON.parse(readFileSync(fixture));
function pageOf(data, has_more = false) {
  return {object: 'list', data, has_more, first_id: data[0].id, last_id: data.at(-1).id};
}
const cases = [
  ['filtered descending', undefined, [[d, c], [a]], 2],
  ['resumed', a.id, [[b, c], [d]], 2],
  ['same page', undefined, [[a, a, b]], 0],
  ['wrong initial run', undefined, [[{...a, run_id: 'elsewhere'}]], 0],
  ['wrong initial eval', undefined, [[{...a, eval_id: 'elsewhere'}]], 0],
  ['after in middle', a.id, [[b, a, d]], 0],
  ['earlier page', undefined, [[a, b], [c], [a, d]], 2],
  ['same ID new index', undefined, [[a, b], [{...c, id: a.id}, d]], 1],
  ['same index new ID', undefined, [[a, b], [{...c, datasource_item_id: 0}, d]], 1],
  ['wrong next run', undefined, [[a], [{...b, run_id: 'elsewhere'}]], 1],
  ['wrong next eval', undefined, [[a], [{...b, eval_id: 'elsewhere'}]], 1],
  ['negative index', undefined, [[{...a, datasource_item_id: -1}]], 0],
  ['unsafe index', undefined, [[{...a, datasource_item_id: 2**53}]], 0],
];
const mismatches = [];
for (const [name, initial, groups, accepted] of cases) {
  const received = [];
  let calls = 0;
  const items = new OpenAI({apiKey: 'offline', baseURL: 'http://localhost/proxy/v1', maxRetries: 0,
    fetch: async (input, init) => {
      const url = new URL(input);
      if (url.protocol === 'data:') return fetch(input, init);
      assert.equal(init.method, 'GET');
      assert.equal(url.pathname, '/proxy/v1/evals/' + a.eval_id + '/runs/' + a.run_id + '/output_items');
      assert.equal(url.searchParams.get('after'), calls ? groups[calls - 1].at(-1).id : initial ?? null);
      const body = pageOf(groups[calls++], calls < groups.length);
      const result = Response.json(body);
      // Custom fetch implementations may omit the URL. Cover both forms.
      if (!name.includes('next')) Object.defineProperty(result, 'url', {value: url.href});
      return result;
    }}).evals.runs.outputItems;
  const list = after => items.list(a.run_id, {eval_id: a.eval_id, after, limit: 3,
    order: name.includes('descending') ? 'desc' : 'asc'});
  let rejected = false;
  try {
    for await (const page of iterEvalPages('eval.run.output_item', list, initial)) received.push(page.data);
  } catch (error) {
    if (!(error instanceof TypeError && error.message.startsWith('Invalid Evals response field '))) throw error;
    rejected = true;
  }
  assert.equal(calls, groups.length, name);
  if (rejected !== (accepted < groups.length)) mismatches.push(name);
  else assert.deepEqual(received, groups.slice(0, accepted), name);
}
const standalone = [
  ['eval', [definition.reply, definition.reply]],
  ['eval.run', [runs[0], {...runs[1], eval_id: 'different'}]],
  ['eval.run', [runs[0], runs[0], runs[1]]],
  ['eval.run.output_item', [a, {...b, id: ''}, c]],
  ['eval.run.output_item', [a, {...b, eval_id: 'different'}]],
  ['eval.run.output_item', [a, {...b, run_id: 'different'}]],
  ['eval.run.output_item', [a, {...b, datasource_item_id: 0}]],
];
for (const [i, [kind, records]] of standalone.entries()) {
  try {
    await readEvalPage(kind, {asResponse: async () => Response.json(pageOf(records))});
    mismatches.push('single page ' + i);
  } catch (error) {
    assert.match(error.message, /^Invalid Evals response field /);
  }
}
assert.deepEqual(mismatches, []);

// A custom SDK transport can return a response with no final URL.
// Retain the actual request cursor even when the caller omitted scope.after.
const current = runs[0].id, parent = runs[0].eval_id;
const cursorRequest = (data, suffix) => new OpenAI({
  apiKey: 'offline', baseURL: 'http://localhost/v1', maxRetries: 0,
  fetch: async input => {
    const url = new URL(input);
    assert.deepEqual(url.searchParams.getAll('after'), [current]);
    const result = Response.json(pageOf(data));
    if (suffix !== undefined) Object.defineProperty(result, 'url', {value:url.origin + url.pathname + suffix});
    return result;
  },
}).evals.runs.list(parent, {after:current});
const collection = {eval_id:parent};
await assert.rejects(readEvalPage('eval.run', cursorRequest([runs[0]]), collection), /last_id/);
await assert.rejects(readEvalPage('eval.run', cursorRequest([runs[1]]),
  {...collection, after:runs[2].id}), /after/);
for (const suffix of ['', '?after=other', '?after=' + current + '&after=other']) {
  await assert.rejects(readEvalPage('eval.run', cursorRequest([runs[1]], suffix), collection), /after/);
}
for (const suffix of [undefined, '?after=' + current]) {
  assert.deepEqual(await readEvalPage('eval.run', cursorRequest([runs[1]], suffix), collection),
    pageOf([runs[1]]));
}

// SDK-compatible fetch responses with and without a final URL.
const runRequest = (data, more, suffix) => ({asResponse: async () => {
  const response = Response.json(pageOf(data, more));
  if (suffix !== undefined) Object.defineProperty(response, 'url', {
    value: 'http://localhost/prefix/evals/' + a.eval_id + '/runs' + suffix,
  });
  return response;
}});
await assert.rejects(readEvalPage('eval.run',
  runRequest([{...runs[0], eval_id: 'other'}], false, '')), /eval_id/);
await assert.rejects(readEvalPage('eval.run',
  runRequest(runs, false, '?after=' + runs[1].id)), /field id/);
const switched = iterEvalPages('eval.run', after => after
  ? runRequest([{...runs[1], eval_id: 'other'}], false)
  : runRequest([runs[0]], true));
await switched.next();
await assert.rejects(switched.next(), /eval_id/);
const skipped = iterEvalPages('eval.run', () => runRequest([runs[2]], false, '?after=' + runs[1].id),
  runs[0].id);
await assert.rejects(skipped.next(), /after/);
const scope = {eval_id: a.eval_id, run_id: a.run_id, after: a.id};
const noUrl = records => ({asResponse: async () => Response.json(pageOf(records))});
assert.deepEqual(await readEvalPage('eval.run.output_item', noUrl([b]), scope), pageOf([b]));
await assert.rejects(readEvalPage('eval.run.output_item', noUrl([a, b]), scope), /field id/);
await assert.rejects(readEvalPage('eval.run.output_item', noUrl([b]), {eval_id: a.eval_id}), /run_id/);
await assert.rejects(readEvalPage('eval.run', runRequest([runs[0]], false),
  {eval_id: 'elsewhere'}), /eval_id/);
for (const field of ['eval_id', 'run_id']) {
  let requests = 0;
  const changed = iterEvalPages('eval.run.output_item', after => {
    assert.equal(after, a.id);
    requests++;
    return noUrl([{...b, [field]: 'other'}]);
  }, scope);
  await assert.rejects(changed.next(), new RegExp(field));
  assert.equal(requests, 1);
}
const independent = () => iterEvalPages('eval.run', after => after
  ? runRequest([runs[2]], false, '?after=' + after) : runRequest(runs.slice(0, 2), true, ''));
const branches = [independent(), independent()];
for (const branch of branches) {
  const {value} = await branch.next();
  assert.equal(value.last_id, runs[1].id);
  value.last_id = 'changed-by-caller';
  value.has_more = false;
}
for (const branch of branches) {
  assert.deepEqual((await branch.next()).value, pageOf([runs[2]]));
  assert.equal((await branch.next()).done, true);
}
const receipts = {header: 'Idempotency-Key', lookup_field: 'q4t_replay_only', lookup_value: true,
  match: 'same_client_key_target_and_body', replay: 'current_resource',
  missing_receipt: 'stored_write_outcome_unknown',
  post_paths: ['/v1/evals', '/v1/evals/{eval_id}', '/v1/evals/{eval_id}/runs']};
const lookup = {key: 'original-1', capabilities: {evals: {write_receipts: receipts}}};
const body = Object.freeze({name: 'first', toJSON() { return {name: this.name}; }});
const writes = rows.filter(r => r.method === 'POST').slice(0, 3);
const recover = row => recoverEvalWrite(actor([{...row, lookup: true}]), row.path, body, lookup);
for (const name of ['IDEMPOTENCY-Key', 'x-Stainless-retry-count']) {
  const sdk = new OpenAI({apiKey:'offline',baseURL:'http://localhost/v1',defaultHeaders:{[name]:'7'},
    fetch:() => assert.fail('unexpected request')});
  await assert.rejects(recoverEvalWrite(sdk, '/v1/evals', body, lookup), /operation headers/);
}
for (const overrides of [{baseURL: 'http://localhost/v1?tenant=x'}, {defaultQuery: {extra: '1'}},
    ...['method', 'headers', 'body', 'signal'].map(k => ({fetchOptions: {[k]: undefined}}))]) {
  const sdk = new OpenAI({apiKey: 'offline', baseURL: 'http://localhost/v1', ...overrides,
    fetch: () => assert.fail('unexpected request')});
  await assert.rejects(recoverEvalWrite(sdk, '/v1/evals', body, lookup), /Unexpected SDK override/);
}
{
  const defaults = {};
  const urls = [];
  const sdk = new OpenAI({apiKey:'offline', baseURL:'http://localhost/v1', defaultQuery:defaults,
    fetch:async url => {
      urls.push(String(url));
      return Response.json(writes[0].reply);
    }});
  const pending = recoverEvalWrite(sdk, writes[0].path, body, lookup);
  defaults.beta = 'true';
  assert.deepEqual(await pending, writes[0].reply);
  assert.deepEqual(urls,['http://localhost'+writes[0].path]);
  assert.deepEqual(sdk._options.defaultQuery,{beta:'true'});
}
const beforeLookup = sent;
for (const row of writes) assert.deepEqual(await recover({...row, status: 200}), row.reply);
for (const [path, request, override] of [
  ['/v1/evals', body, {capabilities: {}}], ['/v1/evals', body, {key: 'a,b'}],
  ['/v1/evals', {q4t_replay_only: false}, {}], ['/v1/evals/eval_a/../runs', body, {}],
  ['/v1/evals', body, {capabilities: {evals: {write_receipts: {...receipts, post_paths: []}}}}],
]) {
  await assert.rejects(recoverEvalWrite(actor([]), path, request, {...lookup, ...override}), TypeError);
}
for (const [row, field] of [[writes[1], 'id'], [writes[2], 'eval_id']]) {
  await assert.rejects(recover({...row, reply: {...row.reply, [field]: 'eval_other'}}), TypeError);
}
for (const status of [409, 503]) {
  const error = {...definition, status, reply: {error: {message: 'unknown'}}};
  await assert.rejects(recover(error), e => e.status === status);
}
assert.equal(sent - beforeLookup, 7);
const beforeWire = sent;
for (const row of writes) await assert.rejects(recover({...row, status: 201}), /headers/);
const edit = writes[1], cancel = rows.filter(r => r.method === 'POST').at(-1);
for (const [row, kind, issue] of [
  [edit, 'eval', sdk => sdk.evals.update(edit.reply.id, {})],
  [cancel, 'eval.run', sdk => sdk.evals.runs.cancel(cancel.reply.id, {eval_id:cancel.reply.eval_id})],
]) {
  assert.deepEqual(await readEvalResource(kind, issue(actor([row]))), row.reply);
  await assert.rejects(readEvalResource(kind, issue(actor([{...row, status:201}]))), /headers/);
  const reply = {...row.reply, id:row.reply.id + '_different'};
  await assert.rejects(readEvalResource(kind, issue(actor([{...row, reply}]))), /field id/);
}
for (const bad of [{status: 206}, {raw: '{"first_id":null,' + JSON.stringify(pages[1].reply).slice(1)}]) {
  const reads = actor([pages[0], {...pages[1], ...bad}, pages[1]]).evals.runs.outputItems;
  const list = after => reads.list(item.run_id, {...opts, after});
  const iterator = iterEvalPages('eval.run.output_item', list);
  const first = (await iterator.next()).value;
  await assert.rejects(iterator.next(), TypeError);
  assert.deepEqual(await readEvalPage('eval.run.output_item', list(first.last_id), first.last_id), pages[1].reply);
}
assert.equal(sent - beforeWire, 15);
console.log(JSON.stringify({version, calls: sent, write_lookups: beforeWire - beforeLookup, verified_pages: actual.length,
  checked_wire: sent - beforeWire,
  identity_scenarios: cases.length + standalone.length,
  independent_iterators: branches.length, bound_run_requests: true, explicit_scope: true,
  malformed_pages: invalid.length, malformed_posts: 4, repeated_cursor: true, foreign_status: 404}));

// Replay Evals responses with one installed Node SDK and the selected service's reader.
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {resolve} from 'node:path';
import {pathToFileURL} from 'node:url';
import {gunzipSync} from 'node:zlib';

const [directory, wire, phase, sdk, sdkDir] = process.argv.slice(2);
const readerPath = resolve(directory, 'tools/serve_responses/eval_client.mjs');
const {readEvalPage, readEvalResource} = await import(pathToFileURL(readerPath));
const {default: OpenAI, BadRequestError, NotFoundError} =
  await import(pathToFileURL(resolve(sdkDir, 'index.mjs')));
const version = JSON.parse(readFileSync(resolve(sdkDir, 'package.json'))).version;
assert.equal(sdk, 'node-' + version);
const capture = JSON.parse(gunzipSync(readFileSync(wire)))[phase];
const selected = capture.requests.filter(row => row.path.startsWith('/v1/evals'));
assert.equal(selected.length, 8);

let offset = 0;
async function replay(input, init) {
  const request = new Request(input, init);
  const url = new URL(request.url);
  const row = selected[offset++];
  assert.equal(request.method, row.method);
  assert.equal(url.pathname, row.path);
  assert.deepEqual([...url.searchParams].sort(), [...new URLSearchParams(row.query)].sort());
  assert.equal(request.headers.get('authorization'), 'Bearer ' + row.tenant);
  return Response.json(row.reply, {status: row.status, headers: {'x-request-id': row.id}});
}

async function read(client, row, definition, source) {
  const parts = row.path.split('/');
  assert.deepEqual(parts.slice(1, 3), ['v1', 'evals']);
  const [, , , id, , run] = parts;
  if (row.method === 'POST') {
    if (parts.length === 3) {
      await client.evals.create({name: 'label admission at managed switch',
        data_source_config: {type: 'logs'}, testing_criteria: definition.testing_criteria});
    } else {
      assert.deepEqual(parts.slice(4), ['runs']);
      await client.evals.runs.create(id, {data_source: source});
    }
    assert.fail('SDK accepted a recorded HTTP error');
  }
  assert.equal(row.method, 'GET');
  if (parts.length === 4) return readEvalResource('eval', client.evals.retrieve(id));
  if (parts.length === 6) {
    return readEvalResource('eval.run', client.evals.runs.retrieve(run, {eval_id: id}));
  }
  assert.deepEqual(parts.slice(6), ['output_items']);
  return readEvalPage('eval.run.output_item', client.evals.runs.outputItems.list(
    run, {eval_id: id, order: 'asc', limit: 10}));
}

const users = Object.fromEntries(['owner', 'peer'].map(tenant => [tenant, new OpenAI({
  apiKey: tenant, baseURL: 'http://capture.invalid/v1', maxRetries: 0, fetch: replay,
})]));
const observed = {typed: 0, not_found: 0, bad_request: 0};
for (const row of selected) {
  try {
    const value = await read(users[row.tenant], row, selected[0].reply,
                             selected[1].reply.data_source);
    assert.equal(row.status, 200);
    assert.deepEqual(value, row.reply);
    ++observed.typed;
  } catch (error) {
    if (row.status === 200) throw error;
    assert.ok(error instanceof (row.status === 400 ? BadRequestError : NotFoundError));
    assert.equal(error.status, row.status);
    assert.equal(error.code, row.reply.error.code);
    assert.equal(error.param, row.reply.error.param);
    assert.equal(error.headers.get('x-request-id'), row.id);
    ++observed[row.status === 400 ? 'bad_request' : 'not_found'];
  }
}
assert.equal(offset, selected.length);
console.log(JSON.stringify({sdk, role: phase, ...observed, rows: capture.rows}));

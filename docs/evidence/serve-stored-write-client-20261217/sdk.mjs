import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { pathToFileURL } from 'node:url';

const [client, pkg] = process.argv.slice(2);
const { default: OpenAI } = await import(pathToFileURL(resolve(pkg, 'index.mjs')));
const { recoverStoredWrite, ResponseStreamProtocolError } =
  await import(pathToFileURL(resolve(client, 'tools/serve_responses/stream_client.mjs')));
const version = JSON.parse(readFileSync(resolve(pkg, 'package.json'))).version;
const { receipt, rows } = JSON.parse(readFileSync(0, 'utf8'));
const capabilities = { application_state: { stored_write_receipts: receipt } };
const result = [], sent = [];
let row;
const sdk = new OpenAI({ maxRetries: 2, apiKey: 'fixture', baseURL: 'https://q4t.invalid/v1',
  fetch: async (url, options) => {
    const req = new URL(url), headers = new Headers(options.headers);
    assert.equal(req.origin, 'https://q4t.invalid');
    assert.equal(headers.get('authorization'), 'Bearer fixture');
    sent.push([options.method, req.pathname + req.search, headers.get('idempotency-key'),
      headers.get('x-stainless-retry-count'), JSON.parse(options.body)]);
    if (!row.status) throw new TypeError('response lost');
    return Response.json(row.reply, { status: row.status });
  } });
const original = sdk.buildURL;
for (row of rows) {
  assert.equal(sdk.buildURL, original);
  assert.equal(sdk.maxRetries, 2);
  const first = sent.length;
  let outcome;
  try {
    const reply = await recoverStoredWrite(sdk, row.path, row.body, { key: row.key, capabilities });
    assert.deepEqual(reply, row.reply);
    outcome = 'ok';
  } catch (err) {
    if (err instanceof ResponseStreamProtocolError) outcome = 'protocol';
    else if (err instanceof OpenAI.APIConnectionError) outcome = 'disconnect';
    else if (err.status && err.status === row.status) outcome = err.code;
    else throw err;
  }
  assert.deepEqual(sent.slice(first), [['POST', row.path, row.key, '0', { ...row.body, q4t_replay_only: true }]]);
  assert.equal(outcome, row.expect, row.name);
  result.push([row.name, outcome, sent.length - first]);
}
console.log(JSON.stringify({ sdk: 'node-' + version, cases: { node: result } }));

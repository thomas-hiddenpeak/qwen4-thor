import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {resolve} from 'node:path';
import {pathToFileURL} from 'node:url';
import {gunzipSync} from 'node:zlib';

const sdk = process.argv[2];
const {default: OpenAI} = await import(pathToFileURL(resolve(sdk, 'index.mjs')));
const wire = JSON.parse(gunzipSync(readFileSync(new URL('http.json.gz', import.meta.url))));
const run = JSON.parse(readFileSync(new URL('result.json', import.meta.url))).business;
const statuses = Object.fromEntries(run.requests.map(r => [r.name, r.http]));
const names = ['stored', 'denied', 'foreign-response', 'upstream-error'];
const calls = [];
const fetch = async (input, init) => {
  const name = names[calls.length];
  const create = name === 'denied' || name === 'upstream-error';
  assert.equal(init?.method ?? input.method, create ? 'POST' : 'GET');
  assert.equal(new URL(input.url ?? input).pathname, '/v1/responses' + (create ? '' : '/' + run.response_id));
  calls.push(name);
  return new Response(wire[name], {status: statuses[name], headers: {'content-type':'application/json'}});
};
const client = new OpenAI({apiKey:'offline', baseURL:'https://fixture.invalid/v1', maxRetries:0, fetch});
const stored = await client.responses.retrieve(run.response_id);
assert.equal(stored.id, run.response_id);
assert.equal(stored.output_text, run.tree);
const errors = [];
for (const [name, type] of [['denied', OpenAI.PermissionDeniedError], ['foreign-response', OpenAI.NotFoundError],
                            ['upstream-error', OpenAI.InternalServerError]]) {
  await assert.rejects(() => name === 'foreign-response' ? client.responses.retrieve(run.response_id)
    : client.responses.create({model:'recorded', input:'Read the project record.'}), error => {
    assert.ok(error instanceof type);
    assert.equal(error.status, statuses[name]);
    assert.equal(error.code, JSON.parse(wire[name]).error.code);
    errors.push({case:name, status:error.status, code:error.code, exception:error.constructor.name});
    return true;
  });
}
assert.deepEqual(calls, names);
const version = JSON.parse(readFileSync(resolve(sdk, 'package.json'))).version;
console.log(JSON.stringify({version, tree:stored.output_text, calls, errors}));

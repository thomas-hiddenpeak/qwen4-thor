import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {resolve} from 'node:path';
import {pathToFileURL} from 'node:url';

const pkg = process.argv[2];
const {default: OpenAI} = await import(pathToFileURL(resolve(pkg, 'index.mjs')));
const {version} = JSON.parse(readFileSync(resolve(pkg, 'package.json')));
const cfg = JSON.parse(readFileSync(0, 'utf8'));
assert.equal(cfg.sdk, 'node-' + version);
const path = '/v1/responses/' + cfg.id + '?beta=true';
const calls = [];
async function send(url, options) {
  const count = calls.length;
  const headers = new Headers(options.headers);
  assert(count < 2);
  assert.equal(String(url), cfg.origin + path);
  assert.equal(options.method, 'DELETE');
  assert(!options.body);
  assert.equal(headers.get('authorization'), 'Bearer ' + cfg.key);
  assert.equal(headers.get('x-stainless-retry-count'), String(count));
  assert.equal(headers.get('openai-beta'), cfg.beta);
  assert(!headers.has('idempotency-key'));
  const row = {method: options.method, path: new URL(url).pathname + new URL(url).search,
    count: headers.get('x-stainless-retry-count'), beta: headers.get('openai-beta')};
  calls.push(row);
  if (count || cfg.loss === 'after') {
    const response = await fetch(url, {...options, redirect: 'error'});
    const retry = response.headers.get('x-should-retry');
    Object.assign(row, {status: response.status, retry: retry === null ? [] : [retry],
      body: await response.clone().json()});
    if (count) return response;
  }
  throw new Error('simulated lost response');
}

const client = new OpenAI({apiKey: cfg.key, baseURL: cfg.origin + '/v1', timeout: 12000,
  maxRetries: 2, fetch: send});
const named = !!client.beta.responses;
try {
  if (named) {
    const options = cfg.beta ? {headers: {'OpenAI-Beta': cfg.beta}} : {};
    await client.beta.responses.delete(cfg.id, {}, options);
  } else {
    await client.delete(path.slice(3));
  }
  assert.fail('Unexpected successful deletion');
} catch (error) {
  assert(error instanceof OpenAI.APIError);
  console.log(JSON.stringify({sdk: cfg.sdk, mode: 'node', loss: cfg.loss,
    access: named ? 'resource' : 'sdk_delete', calls, status: error.status, code: error.code}));
}

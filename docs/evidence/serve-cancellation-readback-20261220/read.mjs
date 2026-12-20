/** Exercise the SDK with a memory dispatcher, including redirect and retry behavior. */
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {resolve} from 'node:path';
import {pathToFileURL} from 'node:url';
const [root, pkg] = process.argv.slice(2);
const {default: OpenAI} = await import(pathToFileURL(resolve(pkg, 'index.mjs')));
const {version} = JSON.parse(readFileSync(resolve(pkg, 'package.json')));
const {singleWriteClient, readCancellationStatus} = await import(
  pathToFileURL(resolve(root, 'tools/serve_responses/write_client.mjs')));
const cases = JSON.parse(readFileSync(0, 'utf8'));
const results = {}, sent = [];
let current;
const dispatcher = {dispatch(opts, hooks) {
  assert.equal(String(opts.origin), 'https://q4t.invalid');
  assert.equal(opts.path, sent.at(-1)[1]);
  hooks.onConnect(() => {});
  if (sent.length === 1 || current.fault === 'lost') {
    hooks.onError(new Error('lost'));
    return true;
  }
  const headers = ['content-type','application/json','location','/v1/other','x-should-retry','true'];
  hooks.onHeaders(current.fault, headers.map(h => Buffer.from(h)), () => {}, '');
  hooks.onData(Buffer.from(current.wire ?? JSON.stringify(current.reply)));
  hooks.onComplete([]);
  return true;
}};
const client = new OpenAI({apiKey:'fixture', maxRetries:2, baseURL:'https://q4t.invalid/gateway/v1',
  fetchOptions:{dispatcher, redirect:'follow'}, fetch:async (url, options) => {
    const u = new URL(url), h = new Headers(options.headers);
    assert.equal(u.origin,'https://q4t.invalid');
    assert.equal(u.hash,'');
    assert.equal(options.dispatcher,dispatcher);
    assert.equal(options.redirect, 'error');
    assert.ok(options.body == null);
    sent.push([options.method, u.pathname+u.search, h.get('x-stainless-retry-count'),
      h.get('openai-beta'), h.get('idempotency-key')]);
    assert.ok(sent.length <= 2);
    return fetch(url, options);
  }});
for (current of cases) {
  sent.length = 0;
  const sdk = singleWriteClient(client);
  const {group, id, parent, target, name, fault} = current;
  try {
    if (group === 'batch') await sdk.batches.cancel(id);
    else if (group === 'vector') await sdk.vectorStores.fileBatches.cancel(id, {vector_store_id:parent});
    else if (group === 'thread') await sdk.beta.threads.runs.cancel(id, {thread_id:parent});
    else if (version === '6.34.0') await sdk.post(target.slice(3));
    else await sdk.evals.runs.cancel(id, {eval_id:parent});
    assert.fail('Expected dropped acknowledgement');
  } catch (e) {
    if (!(e instanceof OpenAI.APIConnectionError)) throw e;
    assert.equal(sent.length, 1);
  }
  let result;
  try {
    result = await readCancellationStatus(client, target);
  } catch (e) {
    if (e instanceof OpenAI.APIConnectionError && [307,308,'lost'].includes(fault)) result = 'unknown';
    else if (e instanceof OpenAI.APIError && e.status === fault && fault !== 200) result = 'unknown';
    else if (e instanceof TypeError && /Unexpected (?:cancellation|status)/.test(e.message) &&
             [200,202,206].includes(fault)) result = 'reject';
    else throw e;
  }
  assert.equal(sent.length, 2);
  assert.equal(client.maxRetries, 2);
  assert.equal(client.fetchOptions.redirect,'follow');
  results[name] = [sent.slice(), result];
}
console.log(JSON.stringify({version, async_:results}));

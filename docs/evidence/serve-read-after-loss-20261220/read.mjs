/** Exercise the SDK with a memory dispatcher, including redirect and retry behavior. */
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {resolve} from 'node:path';
import {pathToFileURL} from 'node:url';
const [root, pkg] = process.argv.slice(2);
const {default: OpenAI} = await import(pathToFileURL(resolve(pkg, 'index.mjs')));
const {version} = JSON.parse(readFileSync(resolve(pkg, 'package.json')));
const {singleWriteClient, readVectorActivity} = await import(
  pathToFileURL(resolve(root, 'tools/serve_responses/write_client.mjs')));
const api = await import(pathToFileURL(resolve(root, 'tools/serve_responses/stream_client.mjs')));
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
    sent.push([options.method, u.pathname+u.search, h.get('x-stainless-retry-count'),
      h.get('openai-beta'), h.get('idempotency-key'), options.body ? JSON.parse(options.body) : null]);
    assert.ok(sent.length <= 2);
    return fetch(url, options);
  }});
for (current of cases) {
  sent.length = 0;
  const sdk = singleWriteClient(client);
  const {group, id, target, name, fault, multi, request} = current;
  const vector = group === 'vector';
  const headers = multi ? {'OpenAI-Beta':'responses_multi_agent=v1'} : {};
  try {
    if (vector) await sdk.vectorStores.search(id, request);
    else if (sdk.beta.responses) await sdk.beta.responses.delete(id, {}, {headers});
    else await sdk.delete(target.slice(3), {headers});
    assert.fail('Expected dropped acknowledgement');
  } catch (e) {
    if (!(e instanceof OpenAI.APIConnectionError)) throw e;
    assert.equal(sent.length, 1, name+' '+String(e.cause));
  }
  let result;
  try {
    if (vector) result = await readVectorActivity(client, target);
    else {
      const resource = await api.retrieveStoredResponse(client, request,
        {responseId:id, beta:true, multiAgent:multi});
      assert.equal(resource.id, id);
      assert.equal(resource.status, 'completed');
      assert.equal(resource.output[0].content[0].text.trim(), '42');
      result = 'visible';
    }
  } catch (e) {
    if (!vector && e instanceof api.ResponsePending) {
      assert.equal(e.response_id, id);
      result = e.status;
    } else if (!vector && fault === 200 && e instanceof api.ResponseStreamProtocolError) result = 'reject';
    else if (e instanceof OpenAI.APIConnectionError && [307,308,'lost'].includes(fault)) result = 'unknown';
    else if (e instanceof OpenAI.APIError && e.status === fault && fault !== 200) result = 'unknown';
    else if (vector && e instanceof TypeError && /Unexpected (?:vector|status)/.test(e.message) &&
             [200,206].includes(fault)) result = 'reject';
    else throw e;
  }
  assert.equal(sent.length, 2);
  assert.equal(client.maxRetries, 2);
  assert.equal(client.fetchOptions.redirect,'follow');
  results[name] = [sent.slice(), result];
}
console.log(JSON.stringify({version, async_:results}));

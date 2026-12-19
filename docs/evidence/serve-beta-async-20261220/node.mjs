// Exercise the original SDK, a single disposable write view and the shipped reader.
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {createInterface} from 'node:readline';
import {pathToFileURL} from 'node:url';
import {singleWriteClient} from '../../tools/serve_responses/write_client.mjs';
import * as reader from './client/tools/serve_responses/stream_client.mjs';

const sdk = process.argv[2];
const {default: OpenAI} = await import(pathToFileURL(sdk + '/index.mjs'));
const version = JSON.parse(readFileSync(sdk + '/package.json')).version;
assert.equal(version, '7.47.0');
const input = createInterface({input: process.stdin, terminal: false});
const commands = input[Symbol.asyncIterator]();
async function command() {
  const {done, value} = await commands.next();
  assert(!done);
  return JSON.parse(value);
}
const {keys, front, model, gateway: first} = await command();
let gateway = first;
const result = {sdk: version, requests: [], node: process.version};
const baseURL = 'https://127.0.0.1:' + front + '/v1';
async function checkpoint(label) {
  console.log(JSON.stringify({label}));
  const reply = await command();
  assert.equal(reply.label, label);
  gateway = reply.gateway;
}
function client(tenant) {
  return new OpenAI({
    apiKey: keys[tenant], baseURL, maxRetries: 0, timeout: 35000,
    async fetch(url, init) {
      const target = new URL(url);
      const headers = new Headers(init.headers);
      assert.equal(target.origin + '/v1', baseURL);
      assert.deepEqual(target.searchParams.getAll('beta'), ['true']);
      assert.equal(headers.get('x-stainless-retry-count'), '0');
      assert.equal(init.redirect, 'error');
      assert(result.requests.length < 18);
      const row = {method: init.method, tenant, gateway, path: target.pathname + target.search,
        retry: headers.get('x-stainless-retry-count'), key: headers.get('idempotency-key'),
        body: init.body == null ? null : JSON.parse(init.body)};
      result.requests.push(row);
      const response = await fetch(url, init);
      row.status = response.status;
      row.retry_hint = response.headers.get('x-should-retry');
      return response;
    }
  });
}
const options = id => ({headers: {'Idempotency-Key': id}});
async function prefix(api, body, key, name, text = false) {
  const frames = result[name] = [];
  const stream = await singleWriteClient(api).beta.responses.create(body, options(key));
  for await (const event of stream) {
    assert.equal(event.sequence_number, frames.length);
    assert(frames.length < 64);
    frames.push(event);
    if (!text || (event.type === 'response.output_text.delta' && event.delta)) {
      return frames[0].response.id;
    }
  }
  throw Error('Expected a stored event prefix');
}
async function exercise() {
  const cap = await fetch(baseURL + '/capabilities', {headers: {Authorization: 'Bearer ' + keys.alpha},
    redirect: 'error', signal: AbortSignal.timeout(8000)});
  assert.equal(cap.status, 200);
  const capabilities = await cap.json();
  result.receipt = capabilities.responses.creation_receipt;
  const origin = client('alpha');
  const foreign = client('beta');
  const base = {model, input: 'What is 17 plus 25? Reply with just the number.',
    temperature: 0, reasoning: {effort: 'none'}, max_output_tokens: 32,
    store: true, background: true, stream: false};
  await checkpoint('baseline');
  const key = 'node-unread';
  const raw = await singleWriteClient(origin).beta.responses.create(base, options(key)).asResponse();
  assert.equal(raw.status, 200);
  assert(!raw.bodyUsed && raw.body && !raw.body.locked);
  await raw.body.cancel();
  result.unread = true;
  await checkpoint('created');
  const lookup = {key, capabilities, beta: true};
  result.recovered = await reader.recoverStoredResponse(origin, base, lookup);
  const byId = {responseId: result.recovered.id, beta: true};
  result.retrieved = await reader.retrieveStoredResponse(origin, base, byId);
  result.late_cancel = await reader.cancelBackgroundResponse(origin, base, byId);
  await assert.rejects(reader.retrieveStoredResponse(foreign, base, byId), {status: 404});
  await assert.rejects(reader.recoverStoredResponse(foreign, base, lookup), e => {
    result.foreign_key = e.code;
    return e.status === 409 && e.code === 'stored_write_outcome_unknown';
  });
  await checkpoint('read_back');
  const streamed = {...base, stream: true, stream_options: {include_obfuscation: false}};
  const second = await prefix(origin, streamed, 'node-zero', 'zero');
  await checkpoint('disconnected');
  assert.notEqual(gateway, first);
  const next = client('alpha');
  const cursor = new reader.ResponseStreamCursor(second, 0);
  result.resumed = await reader.resumeStoredResponse(next, streamed, {cursor, beta: true});
  result.sequence = cursor.sequence_number;
  result.terminal = cursor.terminal;
  result.full = await reader.retrieveStoredResponse(next, streamed, {responseId: second, beta: true});
  await checkpoint('reconnected');
  const long = {...streamed, max_output_tokens: 512,
    input: 'Count from 1 to 500. Write every number on its own line. Begin immediately.'};
  const third = await prefix(next, long, 'node-cancel', 'partial', true);
  await checkpoint('active');
  const target = {responseId: third, beta: true};
  result.cancel = await reader.cancelBackgroundResponse(next, long, target);
  await checkpoint('cancelled');
  result.confirmed = await reader.retrieveStoredResponse(next, long, target);
  await checkpoint('confirmed');
  console.log(JSON.stringify({result}));
}
try {
  await exercise();
} catch (error) {
  // Never forward transport headers, URLs with query values or environment variables.
  console.error('SDK check failed', result.requests.length, error.name, error.status, error.code,
                error.cause?.name, error.cause?.code, error.stack?.split('\n').find(l => l.includes('node.mjs:')));
  process.exitCode = 1;
} finally {
  input.close();
}

/** Keep both the SDK request and the raw response inside the fixture. */
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {resolve} from 'node:path';
import {pathToFileURL} from 'node:url';
const [root, pkg] = process.argv.slice(2);
const {default:OpenAI} = await import(pathToFileURL(resolve(pkg,'index.mjs')));
const {version} = JSON.parse(readFileSync(resolve(pkg,'package.json')));
const api = await import(pathToFileURL(resolve(root,'tools/serve_responses/stream_client.mjs')));
const {rows, capabilities} = JSON.parse(readFileSync(0,'utf8'));
const replies = {}, sent = [];
let row, streaming, state;
const client = new OpenAI({apiKey:'fixture', baseURL:'https://q4t.invalid/v1', maxRetries:2,
  fetchOptions:{redirect:'follow'}, fetch:async (url, opts) => {
    const u = new URL(url), h = new Headers(opts.headers);
    assert.equal(u.origin,'https://q4t.invalid');
    assert.equal(opts.redirect,'error');
    sent.push([opts.method, u.pathname+u.search, h.get('x-stainless-retry-count'), h.get('openai-beta'),
      h.get('idempotency-key'), opts.body ? JSON.parse(opts.body) : null]);
    assert.equal(sent.length,1);
    const raw = Buffer.from(row.raw);
    const offset = raw.indexOf('@invalid@');
    if (offset >= 0) raw[offset] = 255;
    const payload = streaming ? new ReadableStream({
      pull(controller) { state.push('read'); controller.enqueue(raw); controller.close(); },
      cancel() { state.push('closed'); },
    }, {highWaterMark:0}) : raw;
    return new Response(payload, {status: row.status, headers:{'content-type':'application/json; charset=utf-8',
      'x-request-id':'test-id', 'x-should-retry':'true', ...row.headers}});
  }});
for (row of rows) {
  const {action, id, request, beta, name} = row;
  sent.length = 0;
  let result;
  streaming = ['stream','resume'].includes(action);
  state = [];
  const cursor = action === 'resume' ? new api.ResponseStreamCursor(id, row.position) : null;
  const opts = {beta, multiAgent:beta && ['recover','cancel'].includes(action)};
  const lookup = {key:'original', capabilities};
  try {
    if (action === 'conversation') {
      const value = await api.recoverStoredWrite(client, '/v1/conversations', request, lookup);
      assert.equal(value.id, id);
    } else {
      const value = await (cursor ? api.resumeStoredResponse(client, request, {...opts, cursor}) :
        ['recover','stream'].includes(action) ? api.recoverStoredResponse(client, request, {...opts, ...lookup}) :
        action === 'retrieve' ? api.retrieveStoredResponse(client, request, {...opts, responseId:id}) :
        api.cancelBackgroundResponse(client, request, {...opts, responseId:id}));
      assert.equal(value.id, id);
      assert.equal(value.status, 'completed');
      assert.equal(value.output[0].content[0].text.trim(), '42');
      if (!streaming) assert.equal(value._request_id, 'test-id');
    }
    result = 'ok';
  } catch (e) {
    if (e instanceof api.ResponsePending) {
      assert.equal(e.response_id, id);
      assert.equal(e.status, 'queued');
      result = 'pending';
    } else if (e instanceof api.ResponseStreamProtocolError) result = 'protocol';
    else if (e instanceof OpenAI.APIError && e.status === row.status) result = String(e.status);
    else if (e instanceof TypeError && /\/(type|uppercase)$/.test(name)) result = 'TypeError';
    else throw e;
  }
  assert.equal(sent.length, 1);
  if (streaming) {
    assert.deepEqual(state, result === 'protocol' ? ['closed'] : ['read']);
    if (cursor) {
      assert.equal(cursor.terminal, result === 'ok');
      assert.equal(cursor.sequence_number, cursor.terminal ? 9 : row.position);
    }
  }
  assert.equal(client.maxRetries, 2);
  assert.equal(client.fetchOptions.redirect, 'follow');
  replies[name] = [sent[0], result];
}
console.log(JSON.stringify({version, async_:replies}));

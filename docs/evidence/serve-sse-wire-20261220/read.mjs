/** Feed Fetch bytes on demand and record cancel versus normal EOF. */
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {resolve} from 'node:path';
import {pathToFileURL} from 'node:url';
const [root, pkg] = process.argv.slice(2);
const {default:OpenAI} = await import(pathToFileURL(resolve(pkg,'index.mjs')));
const {version} = JSON.parse(readFileSync(resolve(pkg,'package.json')));
const api = await import(pathToFileURL(resolve(root,'tools/serve_responses/stream_client.mjs')));
const {rows, capabilities} = JSON.parse(readFileSync(0,'utf8'));
const results = {}, sent = [];
let state, row, source, pulls;
const client = new OpenAI({apiKey:'fixture', baseURL:'https://q4t.invalid/v1', maxRetries:2,
  logLevel:'off', fetchOptions:{redirect:'follow'}, fetch:async (url, opts) => {
    const u = new URL(url), h = new Headers(opts.headers);
    assert.equal(u.origin,'https://q4t.invalid');
    assert.equal(opts.redirect,'error');
    sent.push([opts.method, u.pathname+u.search, h.get('x-stainless-retry-count'), h.get('openai-beta'),
      h.get('idempotency-key'), opts.body ? JSON.parse(opts.body) : null]);
    const raw = Buffer.from(row.raw);
    const bad = raw.indexOf('@invalid@');
    if (bad >= 0) raw[bad] = 255;
    const step = row.split || raw.length;
    let next = 0;
    const payload = new ReadableStream({
      pull(controller) {
        ++pulls;
        if (next < raw.length) {
          controller.enqueue(raw.subarray(next, next+step));
          next += step;
        } else if (row.result === 'disconnect') {
          state.push('lost');
          controller.error(new Error('lost'));
        } else {
          state.push('eof');
          controller.close();
        }
      },
      cancel() { state.push('closed'); },
    }, {highWaterMark:0});
    source = payload;
    return new Response(payload, {headers:{'content-type':'text/event-stream'}});
  }});
for (row of rows) {
  const {id, request, beta} = row;
  const cursor = row.action === 'resume' ? new api.ResponseStreamCursor(id, row.position) : null;
  let outcome;
  sent.length = 0;
  pulls = 0;
  state = [];
  try {
    const data = await (cursor ? api.resumeStoredResponse(client, request, {beta, cursor}) :
      api.recoverStoredResponse(client, request, {beta, key:'original', capabilities}));
    assert.equal(data.id, id);
    assert.equal(data.status, 'completed');
    assert.equal(data.output[0].content[0].text.trim(), '42');
    outcome = 'ok';
  } catch (e) {
    if (e instanceof api.ResponseStreamProtocolError) outcome = 'protocol';
    else if (e.message === 'lost') outcome = 'lost';
    else if (e instanceof SyntaxError || e instanceof OpenAI.APIError) outcome = e.name;
    else throw e;
  }
  assert.equal(sent.length, 1);
  if (/\/bad-(schema|logprobs)$/.test(row.name)) {
    assert.equal(pulls, 0);
    assert.equal(source.locked, false);
  }
  assert.equal(client.maxRetries, 2);
  assert.equal(client.fetchOptions.redirect, 'follow');
  results[row.name] = [sent[0], outcome, cursor?.sequence_number ?? null, cursor?.terminal ?? null, state];
}
console.log(JSON.stringify({version, async_:results}));

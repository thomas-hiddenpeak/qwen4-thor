/** A single in-memory Fetch reply, including raw headers and duplicate fields. */
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {resolve} from 'node:path';
import {pathToFileURL} from 'node:url';
const [root, pkg] = process.argv.slice(2);
const {default: OpenAI} = await import(pathToFileURL(resolve(pkg, 'index.mjs')));
const {version} = JSON.parse(readFileSync(resolve(pkg, 'package.json')));
const api = await import(pathToFileURL(resolve(root, 'write_client.mjs')));
const {rows, capabilities, key} = JSON.parse(readFileSync(0, 'utf8'));
const sent = [], results = {};
let row;
const client = new OpenAI({apiKey:'fixture', baseURL:'https://q4t.invalid/v1', maxRetries:2,
  fetchOptions:{redirect:'follow'}, fetch:async (url, opts) => {
    const u = new URL(url), h = new Headers(opts.headers);
    assert.equal(u.origin, 'https://q4t.invalid');
    assert.equal(opts.redirect, 'error');
    sent.push([opts.method, u.pathname+u.search, h.get('x-stainless-retry-count'), h.get('idempotency-key'),
      opts.body ? JSON.parse(opts.body) : null, h.get('openai-beta')]);
    const raw = Buffer.from(row.raw);
    const i = raw.indexOf('@bad@');
    if (i >= 0) raw[i] = 255;
    return new Response(raw, {status:row.code, headers:{'content-type':'application/json',
      'x-request-id':'probe-id', 'x-should-retry':'true', ...row.headers}});
  }});
for (row of rows) {
  sent.length = 0;
  const original = structuredClone(row.request);
  let verdict;
  try {
    const value = await (row.action === 'activity' ? api.readVectorActivity(client, row.target) :
      row.action === 'cancel' ? api.readCancellationStatus(client, row.target) :
      api.recoverBatchWrite(client, original, {key, capabilities, signal:new AbortController().signal}));
    if (row.result === 'ok') {
      if (original) {
        assert.equal(value._request_id, 'probe-id');
        assert.deepEqual(value, row.reply);
      }
      else {
        assert.equal(value.id, row.reply.id);
        assert.equal(value.status, row.reply.status);
      }
    }
    verdict = 'ok';
  } catch (e) {
    if (e instanceof OpenAI.APIError) {
      assert.equal(e.error?.code, 'observe');
      verdict = String(e.status);
    } else if (e instanceof TypeError) verdict = 'reject';
    else if (e instanceof SyntaxError && row.name.endsWith('/truncated')) verdict = 'syntax';
    else throw e;
  }
  assert.deepEqual(original, row.request);
  assert.equal(client.maxRetries, 2);
  assert.equal(client.fetchOptions.redirect, 'follow');
  assert.equal(sent.length, 1);
  results[row.name] = [sent[0], verdict];
}
console.log(JSON.stringify({version, async_:results}));

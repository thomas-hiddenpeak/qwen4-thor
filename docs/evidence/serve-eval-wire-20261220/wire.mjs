/** Use the SDK's Fetch dispatcher and exercise its actual redirect handling. */
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {resolve} from 'node:path';
import {pathToFileURL} from 'node:url';
const [root, pkg] = process.argv.slice(2);
const {default: OpenAI} = await import(pathToFileURL(resolve(pkg, 'index.mjs')));
const {version} = JSON.parse(readFileSync(resolve(pkg, 'package.json')));
const api = await import(pathToFileURL(resolve(root, 'tools/serve_responses/eval_client.mjs')));
const {rows, capabilities} = JSON.parse(readFileSync(0, 'utf8'));
const sent = [], results = {};
let row, forwarded;
const dispatcher = {dispatch(opts, hooks) {
  assert.equal(String(opts.origin), 'https://q4t.invalid');
  hooks.onConnect(() => {});
  if (++forwarded > 1) throw new Error('additional dispatch');
  hooks.onHeaders(row.status, ['location','/other'].map(x => Buffer.from(x)), () => {}, '');
  hooks.onComplete([]);
  return true;
}};
const client = new OpenAI({apiKey:'fixture', baseURL:'https://q4t.invalid/v1', maxRetries:2,
  fetchOptions:{redirect:'follow', dispatcher}, fetch:async (url, opts) => {
    const u = new URL(url), h = new Headers(opts.headers);
    assert.equal(u.origin, 'https://q4t.invalid');
    assert.equal(opts.redirect, 'error');
    sent.push([opts.method, u.pathname+u.search, h.get('x-stainless-retry-count'),
      h.get('idempotency-key'), JSON.parse(opts.body)]);
    if ([307,308].includes(row.status)) return fetch(url, opts);
    if (row.status === 'lost') throw new Error('lost');
    const raw = Buffer.from(row.raw);
    const i = raw.indexOf('@bad@');
    if (i >= 0) raw[i] = 255;
    return new Response(raw, {status:row.status, headers:{'content-type':'application/json',
      'x-should-retry':'true', ...row.headers}});
  }});
for (row of rows) {
  sent.length = forwarded = 0;
  const original = structuredClone(row.request);
  let verdict;
  try {
    const value = await api.recoverEvalWrite(client, row.target, original, {key:row.key, capabilities});
    if (row.result === 'ok') assert.deepEqual(value, row.reply);
    verdict = 'ok';
  } catch (e) {
    if (e instanceof OpenAI.APIConnectionError) verdict = 'lost';
    else if (e instanceof OpenAI.APIError) {
      assert.deepEqual(e.error, JSON.parse(row.raw).error);
      verdict = String(e.status);
    } else if (e instanceof TypeError) verdict = 'reject';
    else if (e instanceof SyntaxError && row.name.endsWith('/incomplete')) verdict = 'syntax';
    else throw e;
  }
  assert.deepEqual(original, row.request);
  assert.equal(client.maxRetries, 2);
  assert.equal(client.fetchOptions.redirect, 'follow');
  assert.equal(sent.length, 1);
  assert.equal(forwarded, [307,308].includes(row.status) ? 1 : 0);
  results[row.name] = [sent[0], verdict];
}
console.log(JSON.stringify({version, async_:results}));

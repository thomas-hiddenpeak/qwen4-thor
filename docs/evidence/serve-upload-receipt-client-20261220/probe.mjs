import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {resolve} from 'node:path';
import {pathToFileURL} from 'node:url';

const [root, pkg] = process.argv.slice(2);
const {default: OpenAI} = await import(pathToFileURL(resolve(pkg, 'index.mjs')));
const {version} = JSON.parse(readFileSync(resolve(pkg, 'package.json')));
const api = await import(pathToFileURL(resolve(root, 'write_client.mjs')));
const prior = !api.recoverUploadWrite;
const results = {}, sent = [];
let row;
const client = new OpenAI({apiKey:'fixture', baseURL:'https://q4t.invalid/v1', maxRetries:2,
  fetchOptions:{redirect:'follow'}, fetch:async (url, opts) => {
    const u = new URL(url), h = new Headers(opts.headers);
    assert.equal(u.origin, 'https://q4t.invalid');
    assert.equal(opts.redirect, 'error');
    sent.push([opts.method, u.pathname+u.search, h.get('x-stainless-retry-count'),
      h.get('idempotency-key'), JSON.parse(opts.body)]);
    if (!row.code) throw new Error('Lost reply');
    return new Response(row.raw, {status:row.code, headers:{
      'content-type':'application/json', 'x-should-retry':'true', ...row.headers}});
  }});
for (row of JSON.parse(readFileSync(0, 'utf8'))) {
  if (prior && !row.old) continue;
  sent.length = 0;
  const original = structuredClone(row.spec);
  let verdict;
  try {
    if (prior) {
      const current = await api.singleWriteClient(client).uploads.create(original, {
        headers:{'Idempotency-Key':'create'}, query:{q4t_replay_only:'true'},
      });
      verdict = current.id === row.target && current.status === 'cancelled' &&
        current.file == null ? 'cancelled' : 'reject';
    } else {
      const current = await api.recoverUploadWrite(client, original, {
        key:'create', uploadId:row.target, capabilities:row.caps, signal:new AbortController().signal,
      });
      assert.deepEqual(current, JSON.parse(row.raw));
      verdict = current.status;
    }
  } catch (error) {
    if (error.status) verdict = String(error.status);
    else if (error instanceof OpenAI.APIConnectionError) verdict = 'lost';
    else if (error instanceof TypeError) verdict = sent.length ? 'reject' : 'blocked';
    else throw error;
  }
  assert.deepEqual(original, row.spec);
  assert.equal(client.maxRetries, 2);
  results[row.name] = [verdict, [...sent]];
}
console.log(JSON.stringify({version, prior, node:results}));

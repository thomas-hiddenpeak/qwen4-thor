// No network dispatcher. One configured fetch per keyed lookup.
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { pathToFileURL } from 'node:url';
const [root, pkg, mode] = process.argv.slice(2);
const { default: OpenAI } = await import(pathToFileURL(resolve(pkg,'index.mjs')));
const { rows, writes } = JSON.parse(readFileSync(0,'utf8'));
const reader = await import(pathToFileURL(resolve(root,'tools/serve_responses/stream_client.mjs')));
const version = JSON.parse(readFileSync(resolve(pkg,'package.json'))).version;
const results = [];
for (const row of rows) {
  const bound = mode === 'bound';
  if (!bound && !row.posts) continue;
  const snapshot = structuredClone(row.local);
  const context = bound ? { storedMessageItems: row.local } : {};
  if (row.tools) context.storedToolItems = row.tools;
  let sent = 0;
  const original = structuredClone(row.body);
  const client = new OpenAI({ apiKey:'fixture', maxRetries:2, baseURL:'https://q4t.invalid/gateway/v1',
    fetch:async (url,opts) => {
      assert.equal(String(url), 'https://q4t.invalid/gateway'+row.target);
      assert.equal(opts.method,'POST');
      const headers = new Headers(opts.headers);
      assert.equal(headers.get('x-stainless-retry-count'),'0');
      assert.equal(headers.get('idempotency-key'),row.key);
      assert.deepEqual(JSON.parse(opts.body), {...original,q4t_replay_only:true});
      sent++;
      return new Response(JSON.stringify(row.reply),{headers:{'Content-Type':'application/json'}});
    }});
  let result = true;
  try {
    const actual = await reader.recoverStoredWrite(client,row.target,row.body,
      {key:row.key,capabilities:writes, ...context});
    assert.deepEqual(actual,row.reply);
  } catch (error) {
    if (!(error instanceof reader.ResponseStreamProtocolError)) throw error;
    result = false;
  }
  assert.equal(sent,row.posts,row.name);
  assert.deepEqual(snapshot,row.local);
  assert.equal(client.maxRetries,2);
  assert.deepEqual(original,row.body);
  results.push(['async',row.name,result,sent]);
}
console.log(JSON.stringify({['node-'+version]:results}));

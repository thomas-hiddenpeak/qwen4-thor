/** Check typed retrieval, initial listing, and continuation with an explicit parent. */
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {resolve} from 'node:path';
import {pathToFileURL} from 'node:url';
const [root, pkg] = process.argv.slice(2);
const {default: OpenAI} = await import(pathToFileURL(resolve(pkg, 'index.mjs')));
const {version} = JSON.parse(readFileSync(resolve(pkg, 'package.json')));
const reader = await import(pathToFileURL(resolve(root, 'tools/serve_responses/eval_client.mjs')));
const rows = JSON.parse(readFileSync(0, 'utf8'));
const results = {};
let row, sent;
const client = new OpenAI({apiKey:'fixture', baseURL:'https://q4t.invalid/v1', maxRetries:2,
  fetch:async (url, opts) => {
    const u = new URL(url);
    assert.equal(u.origin, 'https://q4t.invalid');
    sent.push([opts.method, u.pathname+u.search, new Headers(opts.headers).get('x-stainless-retry-count')]);
    if (row.route === 'continuation' && sent.length === 1) return Response.json(row.first);
    return new Response(row.raw, {status:row.status, headers:{'content-type':row.mime}});
  }});
const api = client.evals.runs;
for (row of rows) {
  sent = [];
  const scope = {eval_id:row.parent};
  let verdict;
  try {
    let value;
    if (row.route === 'detail') {
      value = await reader.readEvalResource('eval.run', api.retrieve(row.key, scope));
    } else if (row.route === 'list') {
      value = await reader.readEvalPage('eval.run', api.list(row.parent), scope);
    } else {
      const pages = reader.iterEvalPages('eval.run', after => api.list(row.parent, {after}), scope);
      assert.deepEqual((await pages.next()).value, row.first);
      value = (await pages.next()).value;
    }
    if (row.result === 'ok') assert.deepEqual(value, row.reply);
    verdict = 'ok';
  } catch (e) {
    if (!(e instanceof TypeError)) throw e;
    verdict = 'reject';
  }
  assert.equal(client.maxRetries, 2);
  results[row.name] = [sent, verdict];
}
console.log(JSON.stringify({version, async_:results}));

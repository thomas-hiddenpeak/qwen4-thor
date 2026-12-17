import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { pathToFileURL } from 'node:url';
const [root, pkg] = process.argv.slice(2);
const { default: OpenAI } = await import(pathToFileURL(resolve(pkg, 'index.mjs')));
const { recoverStoredWrite, ResponseStreamProtocolError } =
  await import(pathToFileURL(resolve(root, 'tools/serve_responses/stream_client.mjs')));
const version = JSON.parse(readFileSync(resolve(pkg, 'package.json'))).version;
const { rows, capabilities } = JSON.parse(readFileSync(0, 'utf8'));
const results = [];
for (const config of ['plain', 'defaults', 'base_query']) {
  let row;
  const sent = [];
  const client = new OpenAI({ apiKey: 'fixture', maxRetries: 2,
    baseURL: 'https://q4t.invalid/gateway/v1' + (config === 'base_query' ? '?extra=1' : ''),
    defaultQuery: config === 'defaults' ? { extra: '1' } : {},
    fetch: async (url, opts) => {
      const req = new URL(url), headers = new Headers(opts.headers);
      assert.equal(req.origin, 'https://q4t.invalid');
      assert.equal(opts.method, 'POST');
      assert.equal(headers.get('x-stainless-retry-count'), '0');
      assert.equal(headers.get('idempotency-key'), row.key);
      assert.deepEqual(JSON.parse(opts.body), { ...row.body, q4t_replay_only: true });
      sent.push(req.pathname + req.search);
      return Response.json(row.reply);
    } });
  const build = client.buildURL;
  for (row of rows) {
    sent.length = 0;
    let outcome;
    try {
      const reply = await recoverStoredWrite(client, row.target, row.body, { key: row.key, capabilities });
      assert.deepEqual(reply, row.reply);
      outcome = 'accepted';
    } catch (error) {
      if (!(error instanceof ResponseStreamProtocolError)) throw error;
      outcome = 'rejected';
    }
    assert.equal(client.buildURL, build);
    assert.equal(client.maxRetries, 2);
    results.push(['async', config, row.kind, outcome, [...sent]]);
  }
}
console.log(JSON.stringify({ ['node-' + version]: results }));

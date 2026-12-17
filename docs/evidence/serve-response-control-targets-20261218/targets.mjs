import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { pathToFileURL } from 'node:url';
const [root, pkg] = process.argv.slice(2);
const { default: OpenAI } = await import(pathToFileURL(resolve(pkg, 'index.mjs')));
const reader = await import(pathToFileURL(resolve(root, 'tools/serve_responses/stream_client.mjs')));
const version = JSON.parse(readFileSync(resolve(pkg, 'package.json'))).version;
const { rows, capabilities } = JSON.parse(readFileSync(0, 'utf8'));
const results = [];
for (const config of ['clean', 'defaults', 'base_query', 'fragment']) {
  const sent = [];
  let row;
  const client = new OpenAI({ apiKey:'fixture', maxRetries:2,
    baseURL:'https://q4t.invalid/gateway/v1'+({base_query:'?extra=1',fragment:'#x'}[config] ?? ''),
    defaultQuery:config==='defaults' ? {'include[]':'reasoning.encrypted_content'} : {},
    fetch:async (url, opts) => {
      const req = new URL(url), headers = new Headers(opts.headers);
      assert.equal(req.origin, 'https://q4t.invalid');
      assert.equal(headers.get('x-stainless-retry-count'), '0');
      if (['recover', 'stream'].includes(row.name)) {
        assert.equal(headers.get('idempotency-key'), 'test-recovery');
        assert.deepEqual(JSON.parse(opts.body), {...row.body, q4t_replay_only:true});
      } else assert.ok(!opts.body);
      sent.push([opts.method, req.pathname+req.search, req.hash]);
      assert.equal(sent.length, 1);
      const type = row.name==='stream' ? 'text/event-stream' : 'application/json';
      return new Response(row.raw, {status:200,headers:{'content-type':type}});
    } });
  const build = client.buildURL;
  for (row of rows) {
    sent.length = 0;
    const responseId = row.response_id;
    let outcome;
    try {
      const result = await (row.name==='cancel'
        ? reader.cancelBackgroundResponse(client, row.body, {responseId})
        : ['recover', 'stream'].includes(row.name)
          ? reader.recoverStoredResponse(client, row.body, {key:'test-recovery', capabilities})
          : reader.retrieveStoredResponse(client, row.body, {responseId,
              retrievalInclude:row.name==='project' ? ['file_search_call.results','web_search_call.results'] : []}));
      assert.equal(result.id, responseId);
      assert.equal(result.output[0].content[0].text.trim(), '42');
      outcome = result.status;
    } catch (error) {
      if (!(error instanceof reader.ResponseStreamProtocolError)) throw error;
      outcome = 'rejected';
    }
    assert.equal(client.buildURL, build);
    assert.equal(client.maxRetries, 2);
    results.push(['async',config,row.name,outcome,[...sent]]);
  }
}
console.log(JSON.stringify({['node-'+version]:results}));

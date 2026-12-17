// Node's native fetch handles redirects. This dispatcher never opens a socket.
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { pathToFileURL } from 'node:url';
const [root, pkg] = process.argv.slice(2);
const { default: OpenAI } = await import(pathToFileURL(resolve(pkg, 'index.mjs')));
const { rows, capabilities, writes, evals } = JSON.parse(readFileSync(0, 'utf8'));
const name = evals ? 'eval_client.mjs' : 'stream_client.mjs';
const reader = await import(pathToFileURL(resolve(root, 'tools/serve_responses', name)));
const version = JSON.parse(readFileSync(resolve(pkg, 'package.json'))).version;
const recover = evals ? reader.recoverEvalWrite : reader.recoverStoredWrite;
const results = [];
const other = '/gateway/v1/responses/resp_other/cancel';
for (const config of [0,301,302,303,307,308,'body','headers','method','signal']) {
  const sent = [];
  let row;
  const dispatcher = {dispatch(opts, hooks) {
    assert.equal(String(opts.origin), 'https://q4t.invalid');
    sent.push([opts.method, opts.path]);
    const redirect = sent.length === 1 && Number(config);
    if (sent.length>1) {
      assert.equal(sent.length, 2);
      assert.equal(opts.path, other);
    }
    hooks.onConnect(() => {});
    const mime = row.name==='stream' ? 'text/event-stream' : 'application/json';
    const headers = redirect ? ['location',other,'x-should-retry','true'] : ['content-type',mime];
    hooks.onHeaders(redirect || 200, headers.map(x => Buffer.from(x)), () => {}, '');
    if (!redirect) hooks.onData(Buffer.from(row.target ? JSON.stringify(row.reply) : row.raw));
    hooks.onComplete([]);
    return true;
  }};
  const overrides = { body:'{}', headers:{'content-type':'application/json'}, method:'PUT',
    signal:new AbortController().signal };
  const options = {dispatcher,redirect:'follow'};
  if (typeof config==='string') options[config]=overrides[config];
  const client = new OpenAI({ apiKey:'fixture', maxRetries:2,baseURL:'https://q4t.invalid/gateway/v1',
    fetchOptions:options, fetch:(url, opts) => {
      assert.equal(new URL(url).origin, 'https://q4t.invalid');
      assert.equal(opts.dispatcher, dispatcher);
      const h = new Headers(opts.headers);
      if (typeof config!=='string') {
        assert.equal(h.get('x-stainless-retry-count'),'0');
        if (row.target || ['recover','stream'].includes(row.name)) {
          assert.equal(h.get('idempotency-key'),row.key ?? 'test-recovery');
          assert.deepEqual(JSON.parse(opts.body), {...row.body,q4t_replay_only:true});
        } else assert.ok(!opts.body);
      } else if (config==='body') assert.equal(opts.body, '{}');
      else if (config==='headers') assert.equal(h.get('idempotency-key'),null);
      return fetch(url, opts);
    }});
  const build = client.buildURL;
  for (row of rows) {
    if (typeof config==='string' && !row.target && !['stream','recover'].includes(row.name)) continue;
    sent.length = 0;
    const responseId = row.response_id;
    let outcome;
    try {
      const result = await (row.target
        ? recover(client,row.target,row.body,{key:row.key,capabilities:writes})
        : row.name==='cancel' ? reader.cancelBackgroundResponse(client,row.body,{responseId})
        : ['recover', 'stream'].includes(row.name)
          ? reader.recoverStoredResponse(client,row.body,{key:'test-recovery',capabilities})
          : reader.retrieveStoredResponse(client,row.body,{responseId,
              retrievalInclude:row.name==='project' ? ['file_search_call.results','web_search_call.results'] : []}));
      if (row.target) assert.deepEqual(result,row.reply);
      else {
        assert.equal(result.id,responseId);
        assert.equal(result.output[0].content[0].text.trim(),'42');
      }
      outcome='accepted';
    } catch (error) {
      if (evals ? error instanceof TypeError && error.message==='Unexpected SDK override on Evals lookup'
                : error instanceof reader.ResponseStreamProtocolError) outcome='rejected';
      else if (error instanceof OpenAI.APIConnectionError &&
          error.cause?.cause?.message==='unexpected redirect') outcome='redirect_error';
      else throw error;
    }
    assert.equal(client.buildURL,build);
    assert.equal(client.maxRetries,2);
    assert.equal(client.fetchOptions.redirect,'follow');
    results.push(['async',config,row.name,outcome,[...sent]]);
  }
}
console.log(JSON.stringify({['node-'+version]:results}));

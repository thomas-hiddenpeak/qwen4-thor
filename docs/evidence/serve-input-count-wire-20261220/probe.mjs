import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {resolve} from 'node:path';
import {pathToFileURL} from 'node:url';

const [source, pkg] = process.argv.slice(2);
const {default: OpenAI} = await import(pathToFileURL(resolve(pkg, 'index.mjs')));
const {version} = JSON.parse(readFileSync(resolve(pkg, 'package.json')));
const {readCompactWindow, ResponseStreamProtocolError} = await import(pathToFileURL(resolve(source, 'stream_client.mjs')));
const {countResponseInputTokens, singleWriteClient} = await import(pathToFileURL(resolve(source, 'write_client.mjs')));
const cases = JSON.parse(readFileSync(0, 'utf8')), rows = {};
for (const mode of ['key','workload']) {
  const auth = mode === 'key' ? {apiKey:'fixture'} : {workloadIdentity:{
    identityProviderId:'fixture', serviceAccountId:'fixture',
    provider:{tokenType:'jwt', getToken:async ()=>'fixture'}}};
  const trace = [];
  let row, lost;
  const client = new OpenAI({...auth, baseURL:'https://q4t.invalid/gateway/v1', maxRetries:2,
    fetch:async (url, options) => {
      const u = new URL(url);
      if (u.pathname === '/oauth/token') return Response.json({access_token:'fixture',expires_in:3600});
      const h = new Headers(options.headers);
      assert.equal(u.origin, 'https://q4t.invalid');
      assert.equal(h.get('authorization'), 'Bearer fixture');
      assert.equal(options.redirect, 'error');
      trace.push([options.method, u.pathname, [...u.searchParams].sort(), h.get('x-stainless-retry-count'), h.get('openai-beta')]);
      assert.ok(!h.has('idempotency-key'));
      assert.deepEqual(JSON.parse(options.body), row.request);
      assert.ok(trace.length <= (row.name.endsWith('/old-options') ? 2 : 1));
      assert.equal(u.hash, '');
      if (!row.code) {
        lost = true;
        throw new Error('Lost response');
      }
      return new Response(row.raw, {status:row.code, headers:{
        'content-type':'application/json', 'x-should-retry':'true', ...row.headers}});
    }});
  const fetch = client.fetchWithTimeout;
  for (row of cases) {
    const body = structuredClone(row.request);
    const {beta} = row;
    trace.length = 0;
    lost = false;
    let outcome;
    try {
      if (row.path === 'compact') {
        // The control matches the previous static-key example.
        const once = row.control ? client : singleWriteClient(client);
        const options = row.control ? {maxRetries:0, fetchOptions:{redirect:'error'}} : {};
        const pending = beta
          ? once.post('/responses/compact?beta=true', {...options, body})
          : once.responses.compact(body, options);
        const window = await readCompactWindow(pending);
        assert.deepEqual(window, JSON.parse(row.raw));
        outcome = 'window';
      } else if (row.control) {
        const once = singleWriteClient(client);
        const parsed = await (beta ? once.post('/responses/input_tokens?beta=true', {body})
                                   : once.responses.inputTokens.count(body));
        outcome = parsed.input_tokens;
      } else {
        outcome = await countResponseInputTokens(client, body, {beta, signal:new AbortController().signal});
      }
    } catch (e) {
      if (e.status) outcome = String(e.status);
      else if (e instanceof OpenAI.APIConnectionError) outcome = 'lost';
      else if (e instanceof TypeError || e instanceof ResponseStreamProtocolError) outcome = 'reject';
      else throw e;
    }
    assert.equal(lost, !row.code);
    assert.deepEqual(body, row.request);
    assert.equal(client.maxRetries, 2);
    assert.equal(client.fetchWithTimeout, fetch);
    rows[mode+'/'+row.name] = {trace:trace.slice(), outcome};
  }
}
console.log(JSON.stringify({version,node:rows}));

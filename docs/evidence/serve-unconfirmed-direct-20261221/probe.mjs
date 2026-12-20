import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {resolve} from 'node:path';
import {pathToFileURL} from 'node:url';

const [source, pkg] = process.argv.slice(2);
const {default: OpenAI} = await import(pathToFileURL(resolve(pkg, 'index.mjs')));
const {version} = JSON.parse(readFileSync(resolve(pkg, 'package.json')));
const {completeUploadOnce, cancelUploadOnce, cancelChatKitSessionOnce} = await import(pathToFileURL(resolve(source, 'write_client.mjs')));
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
      if (row.action === 'complete') {
        assert.deepEqual(JSON.parse(options.body), row.params.body);
        assert.ok(h.get('content-type').startsWith('application/json'));
      } else assert.ok(options.body == null || options.body === '');
      assert.equal(trace.length, 1);
      assert.equal(u.hash, '');
      if (!row.code && trace.length === 1) {
        lost = true;
        throw new Error('Lost response');
      }
      return new Response(row.raw, {status:row.code || 200, headers:{
        'content-type':'application/json', 'x-should-retry':'true', ...row.headers}});
    }});
  const fetch = client.fetchWithTimeout;
  for (row of cases) {
    trace.length = 0;
    lost = false;
    let outcome;
    try {
      const p = row.params;
      const signal = new AbortController().signal;
      const receipt = row.action === 'complete'
        ? await completeUploadOnce(client, p.request, {uploadId:p.id, completion:p.body, signal})
        : row.action === 'cancel' ? await cancelUploadOnce(client, p.request, {uploadId:p.id, signal})
          : await cancelChatKitSessionOnce(client, p.id, {expiresAt:p.expires, signal});
      assert.deepEqual(receipt, row.receipt, row.name);
      outcome = receipt.status;
    } catch (e) {
      if (e.status) outcome = String(e.status);
      else if (e instanceof OpenAI.APIConnectionError) {
        outcome = 'lost';
      }
      else if (e instanceof TypeError) outcome = trace.length ? 'reject' : 'blocked';
      else throw e;
    }
    assert.equal(lost, !row.code);
    assert.equal(client.maxRetries, 2);
    assert.equal(client.fetchWithTimeout, fetch);
    rows[mode+'/'+row.name] = {trace:trace.slice(), outcome};
  }
}
console.log(JSON.stringify({version,node:rows}));

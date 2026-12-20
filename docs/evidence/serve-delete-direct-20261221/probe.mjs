import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {resolve} from 'node:path';
import {pathToFileURL} from 'node:url';

const [source, pkg] = process.argv.slice(2);
const {default: OpenAI} = await import(pathToFileURL(resolve(pkg, 'index.mjs')));
const {version} = JSON.parse(readFileSync(resolve(pkg, 'package.json')));
const {retrieveStoredResponse} = await import(pathToFileURL(resolve(source, 'stream_client.mjs')));
const {deleteResponseOnce} = await import(pathToFileURL(resolve(source, 'write_client.mjs')));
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
      assert.ok(options.body == null || options.body === '');
      assert.ok(trace.length <= (row.read ? 2 : 1));
      assert.equal(u.hash, '');
      if (!row.code && trace.length === 1) {
        lost = true;
        throw new Error('Lost response');
      }
      return new Response(row.raw, {status:row.code || row.read, headers:{
        'content-type':'application/json', 'x-should-retry':'true', ...row.headers}});
    }});
  const fetch = client.fetchWithTimeout;
  for (row of cases) {
    trace.length = 0;
    lost = false;
    let outcome;
    try {
      const source = row.defaults ? client.withOptions({defaultHeaders:row.defaults}) : client;
      const receipt = await deleteResponseOnce(source, row.target, {multiAgent:row.multi, signal:new AbortController().signal});
      assert.deepEqual(receipt, row.receipt, row.name);
      outcome = 'deleted';
    } catch (e) {
      if (e.status) outcome = String(e.status);
      else if (e instanceof OpenAI.APIConnectionError) {
        outcome = 'lost';
        if (row.read) {
          assert.equal(trace.length, 1);
          assert.equal(trace[0][0], 'DELETE');
          try {
            const value = await retrieveStoredResponse(client, row.request, {
              responseId:row.rid, beta:row.beta, multiAgent:row.multi});
            assert.equal(value.id, row.rid);
            assert.equal(value.status, 'completed');
            assert.equal(value.output[0].content[0].text.trim(), '42');
            outcome = 'visible';
          } catch (err) {
            assert.equal(err.status, 404);
            assert.equal(row.read, 404);
            outcome = 'unknown';
          }
        }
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

import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {resolve} from 'node:path';
import {pathToFileURL} from 'node:url';

const [source, pkg] = process.argv.slice(2);
const {default: OpenAI} = await import(pathToFileURL(resolve(pkg, 'index.mjs')));
const {version} = JSON.parse(readFileSync(resolve(pkg, 'package.json')));
const {readResponseInputPage} = await import(pathToFileURL(resolve(source, 'write_client.mjs')));
const cases = JSON.parse(readFileSync(0, 'utf8')), rows = {};
for (const mode of ['key','workload']) {
  const auth = mode === 'key' ? {apiKey:'fixture'} : {workloadIdentity:{
    identityProviderId:'fixture', serviceAccountId:'fixture',
    provider:{tokenType:'jwt', getToken:async ()=>'fixture'}}};
  const trace = [];
  let status, raw;
  const positions = new Map();
  const client = new OpenAI({...auth, baseURL:'https://q4t.invalid/gateway/v1', maxRetries:2,
    fetch:async (url, options) => {
      const u = new URL(url);
      if (u.pathname === '/oauth/token') return Response.json({access_token:'fixture',expires_in:3600});
      const h = new Headers(options.headers);
      assert.equal(u.origin, 'https://q4t.invalid');
      assert.equal(h.get('authorization'), 'Bearer fixture');
      assert.equal(options.redirect, 'error');
      trace.push([options.method, u.pathname, [...u.searchParams].sort(), h.get('x-stainless-retry-count'), h.get('openai-beta')]);
      assert.ok(!options.body && !h.has('idempotency-key'));
      assert.equal(trace.length, 1);
      assert.equal(u.hash, '');
      if (!status) throw new Error('Lost response');
      return new Response(raw, {status, headers:{
        'content-type':'application/json', 'x-should-retry':'true', location:'/v1/responses/other'}});
    }});
  const fetch = client.fetchWithTimeout;
  for (const row of cases) {
    status = row.code;
    raw = row.raw;
    trace.length = 0;
    let outcome;
    try {
      const query = {...row.query, beta:row.beta, multiAgent:row.multi};
      if (row.after) query.after = positions.get(row.id);
      outcome = await readResponseInputPage(client, row.id, {...query, signal:new AbortController().signal});
      if (row.save) positions.set(row.id, outcome.last_id);
    } catch (e) {
      if (e.status) outcome = [e.status, e.code];
      else if (e instanceof OpenAI.APIConnectionError) outcome = 'lost';
      else if (e instanceof TypeError) outcome = 'reject';
      else throw e;
    }
    assert.equal(client.maxRetries, 2);
    assert.equal(client.fetchWithTimeout, fetch);
    rows[mode+'/'+row.name] = {trace:trace.slice(), outcome};
  }
}
console.log(JSON.stringify({version,node:rows}));

import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {resolve} from 'node:path';
import {pathToFileURL} from 'node:url';

const [source, pkg] = process.argv.slice(2);
const {default: OpenAI} = await import(pathToFileURL(resolve(pkg, 'index.mjs')));
const {version} = JSON.parse(readFileSync(resolve(pkg, 'package.json')));
const {readContainerVisibility} = await import(pathToFileURL(resolve(source, 'write_client.mjs')));
const cases = JSON.parse(readFileSync(0, 'utf8')), rows = {};
for (const mode of ['key','workload']) {
  const auth = mode === 'key' ? {apiKey:'fixture'} : {workloadIdentity:{
    identityProviderId:'fixture', serviceAccountId:'fixture',
    provider:{tokenType:'jwt', getToken:async ()=>'fixture'}}};
  const trace = [];
  let plan;
  const client = new OpenAI({...auth, baseURL:'https://q4t.invalid/v1', maxRetries:2,
    fetch:async (url, options) => {
      const u = new URL(url);
      if (u.pathname === '/oauth/token') return Response.json({access_token:'fixture',expires_in:3600});
      const h = new Headers(options.headers);
      assert.equal(u.origin, 'https://q4t.invalid');
      assert.equal(h.get('authorization'), 'Bearer fixture');
      assert.equal(options.redirect, 'error');
      trace.push([options.method, u.pathname, [...u.searchParams].sort(), h.get('x-stainless-retry-count')]);
      assert.ok(!options.body && !h.has('idempotency-key'));
      const [code,body,headers] = plan[trace.length-1];
      if (!code) throw new Error('Lost response');
      return new Response(body, {status:code, headers:{
        'content-type':'application/json', 'x-should-retry':'true', ...headers}});
    }});
  const fetch = client.fetchWithTimeout;
  for (const row of cases) {
    plan = row.plan;
    trace.length = 0;
    let outcome;
    try {
      outcome = await readContainerVisibility(client, row.key, {
        maxPages:row.budget, signal:new AbortController().signal,
      });
    } catch (e) {
      if (e.status) outcome = String(e.status);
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

import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {resolve} from 'node:path';
import {pathToFileURL} from 'node:url';

const [source, pkg] = process.argv.slice(2);
const {default: OpenAI} = await import(pathToFileURL(resolve(pkg, 'index.mjs')));
const {version} = JSON.parse(readFileSync(resolve(pkg, 'package.json')));
const {iterFilePages} = await import(pathToFileURL(resolve(source, 'files_client.mjs')));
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
      const [code,body] = plan[Math.min(trace.length, plan.length)-1];
      if (code === 401) return Response.json({error:{message:'denial-'+trace.length}}, {status:code});
      return new Response(body, {status:code, headers:{'content-type':'application/json'}});
    }});
  const fetch = client.fetchWithTimeout;
  for (const row of cases) {
    plan = row.plan;
    trace.length = 0;
    const seen = [];
    let outcome = 'done';
    try {
      for await (const page of iterFilePages(client, row.query)) {
        seen.push(page.last_id);
        if (page.has_more) page.last_id = 'edited';
      }
    } catch (e) {
      if (e.status === 401) outcome = e.error.message;
      else if (e instanceof TypeError) outcome = 'rejected';
      else throw e;
    }
    assert.equal(client.maxRetries, 2);
    assert.equal(client.fetchWithTimeout, fetch);
    rows[mode+'/'+row.name] = {trace:trace.slice(), seen, outcome};
  }
}
console.log(JSON.stringify({version,node:rows}));

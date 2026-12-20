/** All authentication and business requests use the local fixture. */
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {resolve} from 'node:path';
import {pathToFileURL} from 'node:url';
const [root, pkg] = process.argv.slice(2);
const {default: OpenAI} = await import(pathToFileURL(resolve(pkg, 'index.mjs')));
const api = await import(pathToFileURL(resolve(root, 'tools/serve_responses/eval_client.mjs')));
const {rows, capabilities} = JSON.parse(readFileSync(0, 'utf8'));

function issue(client, {target,body,key}) {
  return api.recoverEvalWrite(client,target,body,{key,capabilities});
}
const results = {};
for (const identity of ['key', 'workload']) {
  const credentials = identity === 'key' ? {apiKey:'fixture'} : {
    workloadIdentity: {identityProviderId:'fixture', serviceAccountId:'fixture',
      provider: {tokenType:'jwt', getToken:async ()=>'fixture'}},
  };
  const sent = [];
  const client = new OpenAI({...credentials, baseURL:'https://q4t.invalid/v1', maxRetries:2,
    fetch:async (url, options) => {
      const u = new URL(url);
      if (u.pathname === '/oauth/token') return Response.json({access_token:'fixture', expires_in:3600});
      assert.equal(u.origin, 'https://q4t.invalid');
      const h = new Headers(options.headers);
      assert.equal(h.get('authorization'), 'Bearer fixture');
      sent.push([options.method, u.pathname+u.search, h.get('x-stainless-retry-count'),
        h.get('openai-beta'), h.get('idempotency-key'), options.body ? JSON.parse(options.body) : null]);
      return Response.json({error:{message:'attempt-'+sent.length}}, {status:401});
    }});
  for (const row of rows) {
    sent.length = 0;
    await assert.rejects(issue(client, row), error =>
      error.status === 401 && error.error.message === 'attempt-'+sent.length);
    assert.equal(client.maxRetries, 2);
    results[identity+'/'+row.name] = sent.slice();
  }
}
console.log(JSON.stringify({async_:results}));

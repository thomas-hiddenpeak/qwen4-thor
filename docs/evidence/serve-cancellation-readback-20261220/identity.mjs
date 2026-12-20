/** All authentication and business requests use the local fixture. */
import assert from 'node:assert/strict';
import {resolve} from 'node:path';
import {pathToFileURL} from 'node:url';
const [root, pkg] = process.argv.slice(2);
const {default: OpenAI} = await import(pathToFileURL(resolve(pkg, 'index.mjs')));
const api = await import(pathToFileURL(resolve(root, 'tools/serve_responses/write_client.mjs')));
const target = '/v1/batches/batch_fixture/cancel';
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
      sent.push([options.method, u.pathname, new Headers(options.headers).get('x-stainless-retry-count')]);
      return Response.json({error:{message:'fixture'}}, {status:401});
    }});
  for (const method of ['GET','POST']) {
    sent.length = 0;
    const call = method === 'GET' ? api.readCancellationStatus(client, target) :
      api.singleWriteClient(client).batches.cancel('batch_fixture');
    await assert.rejects(call, error => error.status === 401);
    assert.equal(client.maxRetries, 2);
    results[identity+'/'+method] = sent.slice();
  }
}
console.log(JSON.stringify({async_:results}));

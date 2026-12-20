/** Count transport dispatches as well as SDK fetches, including 307 and 308. */
import assert from 'node:assert/strict';
import {resolve} from 'node:path';
import {pathToFileURL} from 'node:url';
const [root, pkg] = process.argv.slice(2);
const {default: OpenAI} = await import(pathToFileURL(resolve(pkg, 'index.mjs')));
const {singleWriteClient} = await import(pathToFileURL(resolve(root, 'tools/serve_responses/write_client.mjs')));
const results = {};
for (const fault of [307, 308, 401, 503, 'reuse', 'post-first', 'list', 'page']) {
  const attempts = [], dispatches = [];
  const dispatcher = {dispatch(opts, hooks) {
    assert.equal(String(opts.origin), 'https://q4t.invalid');
    dispatches.push([opts.method, opts.path]);
    assert.ok(dispatches.length <= 3);
    hooks.onConnect(() => {});
    const status = typeof fault === 'number' && dispatches.length === 1 ? fault : 200;
    const headers = ['content-type','application/json','location','/v1/other','retry-after-ms','1'];
    if (status === 503) headers.push('x-should-retry','true');
    hooks.onHeaders(status, headers.map(h => Buffer.from(h)), () => {}, '');
    hooks.onData(Buffer.from(JSON.stringify(status === 200 ?
      {object:'list', data:[{id:'vs_a'}], has_more:true, last_id:'vs_a'} : {error:{message:'fixture'}})));
    hooks.onComplete([]);
    return true;
  }};
  const credentials = fault !== 401 ? {apiKey:'fixture'} : {
    workloadIdentity:{identityProviderId:'fixture', serviceAccountId:'fixture',
      provider:{tokenType:'jwt', getToken:async ()=>'fixture'}}};
  const client = new OpenAI({...credentials, maxRetries:2, baseURL:'https://q4t.invalid/v1',
    fetchOptions:{dispatcher, redirect:'follow'}, fetch:async (url, options) => {
      const u = new URL(url);
      if (u.pathname === '/oauth/token') return Response.json({access_token:'fixture', expires_in:3600});
      assert.equal(u.origin,'https://q4t.invalid');
      assert.equal(options.dispatcher,dispatcher);
      attempts.push([options.method, u.pathname, options.redirect]);
      return fetch(url, options);
    }});
  const view = singleWriteClient(client);
  const search = () => view.vectorStores.search('vs_fixture', {query:'fixture'},
    {maxRetries:1, fetchOptions:{redirect:'follow'}});
  let outcome = 'success';
  try {
    if (fault === 'post-first') await view.post('/containers', {body:{}});
    if (fault === 'list') await view.vectorStores.list();
    else {
      const pending = search();
      assert.equal(typeof pending.asResponse, 'function');
      const page = await pending;
      if (fault === 'reuse') await search();
      if (fault === 'page') {
        assert.equal(typeof page.getNextPage, 'function');
        await page.getNextPage();
      }
    }
  } catch (error) {
    if (error instanceof OpenAI.APIConnectionError && [307,308].includes(fault)) outcome = 'redirect_error';
    else if (error instanceof OpenAI.APIError && error.status === fault) outcome = String(fault);
    else if (error instanceof TypeError && /already used|Expected an SDK write/.test(error.message))
      outcome = 'blocked';
    else if (fault === 'page' && /No next page/.test(error.message)) outcome = 'no_next_page';
    else throw error;
  }
  assert.equal(client.maxRetries, 2);
  assert.equal(client.fetchOptions.redirect, 'follow');
  results[fault] = {attempts, dispatches, outcome};
}
console.log(JSON.stringify(results));

import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {pathToFileURL} from 'node:url';

const root = pathToFileURL(process.argv[2] + '/');
const {iterFilePages} = await import(new URL('tools/serve_responses/files_client.mjs',root));
const {loadSdk} = await import(new URL('tools/serve_protocol/sdk.mjs',root));
const {OpenAI, version} = loadSdk(process.argv[3], process.argv[4]);
const reports = {async:{}};
for (const [name,spec] of Object.entries(JSON.parse(readFileSync(0)))) {
  const controller = new AbortController(), trace = [], replies = [];
  let started, elapsed, timer;
  const api = new OpenAI({apiKey:'mock',baseURL:'https://offline.invalid/p/v1',
    fetch:async (target, init) => {
      const url = new URL(target);
      assert.equal(init.method,'GET');
      assert.equal(url.pathname,'/p/v1/files');
      const limit = trace.length ? '4':'8';
      assert.deepEqual(Object.fromEntries(url.searchParams),{limit,order:'asc',after:'file_1',purpose:'evals'});
      assert.equal(new Headers(init.headers).get('authorization'),'Bearer mock');
      trace.push(limit);
      const first = trace.length===1;
      if (first) {
        started = performance.now();
        if (spec.cancel) timer = setTimeout(()=>controller.abort(),25);
      } else elapsed = performance.now()-started;
      const response = new Response(first?spec.raw:spec.success,{status:first && !spec.page?503:200,
        headers:first?spec.headers:{'content-type':'application/json'}});
      replies.push(response);
      return response;
    }});
  const old = api.fetchWithTimeout;
  let result;
  try {
    for await (const page of iterFilePages(api,{limit:8,order:'asc',after:'file_1',purpose:'evals',signal:controller.signal})) {
      assert.deepEqual(page, JSON.parse(spec.success));
      result='ok';
    }
  } catch(e) {
    if (controller.signal.aborted && e.name==='AbortError') result='cancel';
    else if (e instanceof TypeError) result='invalid';
    else { assert.equal(e.status,503,name); result='503'; }
  } finally { clearTimeout(timer); }
  assert.equal(api.fetchWithTimeout,old);
  assert.ok(replies.every(r=>r.bodyUsed));
  reports.async[name] = {result,trace,elapsed:elapsed??null};
}
console.log(JSON.stringify({version,reports}));

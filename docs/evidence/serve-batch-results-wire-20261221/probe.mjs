import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {resolve} from 'node:path';
import {pathToFileURL} from 'node:url';

const [source, pkg] = process.argv.slice(2);
const {default: OpenAI} = await import(pathToFileURL(resolve(pkg, 'index.mjs')));
const {version} = JSON.parse(readFileSync(resolve(pkg, 'package.json')));
const {createEmbeddings, createModeration, singleWriteClient} = await import(pathToFileURL(resolve(source, 'write_client.mjs')));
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
      assert.deepEqual(JSON.parse(options.body), row.body);
      assert.equal(trace.length, 1);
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
    const embeddings = row.path === 'embeddings';
    trace.length = 0;
    lost = false;
    let outcome;
    try {
      if (row.control) {
        const obj = await singleWriteClient(client)[row.path].create(body);
        outcome = embeddings ? obj.data.length : obj.results.length;
        assert.ok(embeddings || obj.results[0].flagged === false);
      } else {
        const call = embeddings ? createEmbeddings : createModeration;
        const obj = await call(client, body, {expectedModel:row.model, signal:new AbortController().signal});
        const want = JSON.parse(row.raw);
        if (embeddings && !body.encoding_format) {
          for (const item of want.data) {
            const raw = Buffer.from(item.embedding, 'base64');
            const view = new DataView(raw.buffer, raw.byteOffset, raw.byteLength);
            item.embedding = Array.from({length:raw.length/4}, (_, i) => view.getFloat32(i*4, true));
          }
        }
        assert.deepEqual(obj, want);
        outcome = 'accepted';
      }
    } catch (e) {
      if (e.status) outcome = String(e.status);
      else if (e instanceof OpenAI.APIConnectionError) outcome = 'lost';
      else if (e instanceof TypeError) outcome = 'reject';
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

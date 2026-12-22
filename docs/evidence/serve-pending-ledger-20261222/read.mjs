import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {resolve} from 'node:path';
import {pathToFileURL} from 'node:url';

const [root,pkg] = process.argv.slice(2);
const reader = await import(pathToFileURL(resolve(root,'tools/serve_responses/stream_client.mjs')));
const {default: OpenAI} = await import(pathToFileURL(resolve(pkg,'index.mjs')));
const {version} = JSON.parse(readFileSync(resolve(pkg,'package.json')));
const capabilities = {responses:{creation_receipt:{
  header:'Idempotency-Key', requires_store:true, lookup_field:'q4t_replay_only',
  lookup_value:true, recovery:'retrieve_original_resource_or_stream',
  missing_receipt:'stored_write_outcome_unknown'}}};
const results = {};
for (const [name,row] of Object.entries(JSON.parse(readFileSync(0,'utf8')))) {
  const {id,beta,body,history,approvals,lookup} = row;
  const original = structuredClone(row), calls = [];
  const sdk = new OpenAI({baseURL:'https://q4t.invalid/v1',apiKey:'fixture',maxRetries:2,
    fetch:async (url,init) => {
      calls.push(init.method);
      const u = new URL(url), headers = new Headers(init.headers);
      assert.equal(u.origin,'https://q4t.invalid');
      assert.equal(headers.get('x-stainless-retry-count'),'0');
      assert.equal(init.redirect,'error');
      assert.deepEqual([...u.searchParams],beta ? [['beta','true']] : []);
      if (lookup) {
        assert.equal(init.method,'POST');
        assert.equal(u.pathname,'/v1/responses');
        assert.equal(headers.get('idempotency-key'),'saved');
        assert.deepEqual(JSON.parse(init.body),{...original.body,q4t_replay_only:true});
      } else {
        assert.equal(init.method,'GET');
        assert.equal(u.pathname,'/v1/responses/'+id);
        assert.ok(!init.body && !headers.has('idempotency-key'));
      }
      return Response.json(row.stored);
    }});
  const params = {beta,toolHistory:history,mcpApprovalRequests:approvals};
  let outcome;
  try {
    const result = lookup ?
      await reader.recoverStoredResponse(sdk,body,{...params,key:'saved',capabilities}) :
      await reader.retrieveStoredResponse(sdk,body,{...params,responseId:id});
    assert.ok(['completed','cancelled'].includes(result.status));
    outcome = [result.status,result.id];
  } catch (e) {
    if (e instanceof reader.ResponsePending) outcome = [e.status,e.response_id];
    else {
      assert.ok(e instanceof reader.ResponseStreamProtocolError,name+' '+e);
      outcome = [e.message,e.response_id ?? null];
    }
  }
  assert.deepEqual(row,original);
  results[name]=[calls,outcome];
}
console.log(JSON.stringify({tag:'node-'+version,node:results}));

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
  const {id,beta,request,history,events,method} = row;
  const original = structuredClone(row), calls = [];
  const sdk = new OpenAI({baseURL:'https://q4t.invalid/v1',apiKey:'fixture',maxRetries:2,
    fetch:async (url,init) => {
      calls.push(init.method);
      const u = new URL(url), headers = new Headers(init.headers);
      assert.equal(u.origin,'https://q4t.invalid');
      assert.equal(headers.get('x-stainless-retry-count'),'0');
      assert.equal(init.redirect,'error');
      const expected = beta ? [['beta','true']] : [];
      if (['lookup','known'].includes(method)) {
        assert.equal(init.method,'POST');
        assert.equal(u.pathname,'/v1/responses');
        assert.equal(headers.get('idempotency-key'),'saved');
        assert.deepEqual(JSON.parse(init.body),{...original.request,q4t_replay_only:true});
      } else {
        assert.equal(init.method,'GET');
        assert.equal(u.pathname,'/v1/responses/'+id);
        assert.ok(!init.body && !headers.has('idempotency-key'));
        expected.push(['stream','true']);
        if (method==='resume') expected.push(['starting_after','0']);
      }
      assert.deepEqual([...u.searchParams].sort(),expected.sort());
      const wire = events.map(e=>'event: '+e.type+'\r\ndata: '+JSON.stringify(e)+'\r\n\r\n').join('');
      return new Response(wire,{headers:{'content-type':'text/event-stream'}});
    }});
  const params = {beta,toolHistory:history};
  const cursor = ['lookup','known'].includes(method) ? null : new reader.ResponseStreamCursor(id,0);
  if (method==='known') params.responseId = id;
  if (row.observed) params.observed = row.observed;
  let outcome;
  try {
    const result = ['lookup','known'].includes(method)
      ? await reader.recoverStoredResponse(sdk,request,{...params,key:'saved',capabilities})
      : await reader[method+'StoredResponse'](sdk,request,{...params,cursor});
    assert.equal(result.status,'completed');
    outcome = [result.status,result.id];
  } catch (e) {
    assert.ok(e instanceof reader.ResponseStreamProtocolError,name+' '+e);
    outcome = [e.message,e.response_id ?? null];
  }
  assert.deepEqual(row,original);
  const saved = cursor ? [cursor.response_id,cursor.sequence_number,cursor.terminal] : null;
  results[name]=[calls,outcome,saved];
}
console.log(JSON.stringify({tag:'node-'+version,node:results}));

import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {basename, resolve} from 'node:path';
import {pathToFileURL} from 'node:url';

const [root,pkg] = process.argv.slice(2);
const reader = await import(pathToFileURL(resolve(root,'tools/serve_responses/stream_client.mjs')));
const {default: OpenAI} = await import(pathToFileURL(resolve(pkg,'index.mjs')));
const {version} = JSON.parse(readFileSync(resolve(pkg,'package.json')));
const results = {};
for (const [name,row] of Object.entries(JSON.parse(readFileSync(0,'utf8')))) {
  const {id,mode,beta,body} = row;
  const original = structuredClone(body), calls = [];
  const sdk = new OpenAI({baseURL:'https://q4t.invalid/v1',apiKey:'fixture',maxRetries:0,
    fetch:async (url,init) => {
      const u = new URL(url);
      assert.equal(u.origin,'https://q4t.invalid');
      assert.equal(new Headers(init.headers).get('x-stainless-retry-count'),'0');
      const query = beta ? [['beta','true']] : [];
      if (mode==='cancel') {
        assert.equal(init.method,'POST');
        assert.equal(u.pathname,'/v1/responses/'+id+'/cancel');
        assert.ok(!init.body || init.body==='{}');
      } else {
        assert.equal(init.method,'GET');
        assert.equal(u.pathname,'/v1/responses/'+id);
        for (const k of row.include) query.push(['include[]',k]);
        if (mode==='resume') query.push(['stream','true']);
      }
      assert.deepEqual([...u.searchParams].sort(),query.sort());
      calls.push(init.method);
      return new Response(row.wire ?? row.saved, {
        headers:{'content-type':mode==='resume'?'text/event-stream':'application/json'},
      });
    }});
  const cursor = new reader.ResponseStreamCursor(id);
  let outcome,result;
  try {
    if (mode==='cancel') result=await reader.cancelBackgroundResponse(sdk,body,{beta,responseId:id});
    else if (mode==='get') result=await reader.retrieveStoredResponse(sdk,body,
      {beta,responseId:id,retrievalInclude:row.include});
    else result=await reader.resumeStoredResponse(sdk,body,{beta,cursor,retrievalInclude:row.include});
  } catch (error) {
    assert.ok(error instanceof reader.ResponseStreamProtocolError,name+' '+error);
    assert.equal(error.response_id,id,name);
    outcome=error.message;
  }
  if (result) {
    outcome=result.status;
    assert.equal(outcome,JSON.parse(row.saved).status);
    if (basename(root)==='new') {
      const retrievalInclude=mode==='cancel'?reader.cancellationInclude:row.include;
      assert.deepEqual(reader.responseClientCalls(result,{request:body,responseId:id,retrievalInclude}),[]);
    }
  }
  assert.deepEqual(body,original);
  results[name]=[calls,outcome,cursor.terminal,cursor.sequence_number];
}
console.log(JSON.stringify({tag:'node-'+version,node:results}));

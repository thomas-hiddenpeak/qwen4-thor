import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { pathToFileURL } from 'node:url';

const [root,pkg] = process.argv.slice(2);
const reader = await import(pathToFileURL(resolve(root,'tools/serve_responses/stream_client.mjs')));
const {default:OpenAI} = await import(pathToFileURL(resolve(pkg,'index.mjs')));
const {version} = JSON.parse(readFileSync(resolve(pkg,'package.json')));
const results = {};
for (const [name,row] of Object.entries(JSON.parse(readFileSync(0,'utf8')))) {
  const {id,mode,beta,body,history} = row;
  const original = structuredClone(body), calls = [];
  const sdk = new OpenAI({baseURL:'https://q4t.invalid/v1',apiKey:'fixture',maxRetries:0,
    fetch:async (url, init) => {
      const u = new URL(url);
      assert.equal(u.origin,'https://q4t.invalid');
      const headers = new Headers(init.headers);
      assert.equal(headers.get('x-stainless-retry-count'),'0');
      const query = beta ? {beta:'true'} : {};
      if (mode.startsWith('keyed')) {
        assert.equal(init.method,'POST');
        assert.equal(u.pathname,'/v1/responses');
        assert.equal(headers.get('idempotency-key'),'k-instructions');
        assert.deepEqual(JSON.parse(init.body),{...original,q4t_replay_only:true});
      } else {
        assert.equal(init.method,'GET');
        assert.equal(u.pathname,'/v1/responses/'+id);
        if (['replay','resume'].includes(mode)) query.stream = 'true';
      }
      assert.deepEqual([...u.searchParams].sort(),Object.entries(query).sort());
      calls.push(init.method);
      const stream = ['resume','replay','keyed'].includes(mode);
      return new Response(stream ? row.wire : row.saved, {
        headers:{'content-type':stream ? 'text/event-stream' : 'application/json'},
      });
    }});
  const cursor = new reader.ResponseStreamCursor(id);
  const params = {beta, toolHistory:history ?? undefined};
  const local = {request:body, responseId:id, toolHistory:params.toolHistory};
  let result, outcome;
  try {
    const resource = JSON.parse(row.saved);
    if (mode === 'direct') result = reader.readResponseResource(resource,local);
    else if (mode === 'calls') result = {output:reader.responseClientCalls(resource,local)};
    else if (['live','lookup'].includes(mode)) {
      const events = row.wire.split('\r\n').filter(s=>s.startsWith('data: ')).map(s=>JSON.parse(s.slice(6)));
      const retrieveStored = mode === 'lookup' ? key => sdk.responses.retrieve(key,beta ? {beta:true} : {},
        {maxRetries:0,fetchOptions:{redirect:'error'}}) : undefined;
      result = await reader.readResponseTerminal(events,{...local,cursor,retrieveStored});
    } else if (mode==='get') {
      result = await reader.retrieveStoredResponse(sdk,body,{...params,responseId:id});
    } else if (mode.startsWith('keyed')) {
      result = await reader.recoverStoredResponse(sdk,body,{...params,responseId:id,
        key:'k-instructions',capabilities:row.capabilities});
    } else {
      const call = mode==='resume' ? reader.resumeStoredResponse : reader.replayStoredResponse;
      result = await call(sdk,body,{...params,cursor});
    }
    assert.equal(result.output.length,1);
    assert.equal(result.output[0].call_id,resource.output[0].call_id);
    outcome = 'returned';
  } catch (error) {
    assert.ok(error instanceof reader.ResponseStreamProtocolError,name+' '+error);
    assert.equal(error.response_id,id,name);
    outcome = error.message;
  }
  assert.deepEqual(body,original);
  assert.equal(cursor.response_id,id);
  assert.deepEqual(calls, ['live','direct','calls'].includes(mode) || name.startsWith('catalog/lookup/')
    ? [] : mode.startsWith('keyed') ? ['POST'] : ['GET'],name);
  results[name] = [calls,outcome,cursor.terminal,cursor.sequence_number];
}
console.log(JSON.stringify({tag:'node-'+version,node:results}));

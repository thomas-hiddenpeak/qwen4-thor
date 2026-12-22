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
      if (mode==='cancel') {
        assert.equal(init.method,'POST');
        assert.equal(u.pathname,'/v1/responses/'+id+'/cancel');
        assert.ok(!init.body || init.body==='{}');
      } else if (mode.startsWith('keyed')) {
        assert.equal(init.method,'POST');
        assert.equal(u.pathname,'/v1/responses');
        assert.equal(headers.get('idempotency-key'),'k-generation');
        assert.deepEqual(JSON.parse(init.body),{...original,q4t_replay_only:true});
      } else {
        assert.equal(init.method,'GET');
        assert.equal(u.pathname,'/v1/responses/'+id);

        if (['replay','resume','suffix'].includes(mode)) query.stream = 'true';
        if (mode === 'suffix') query.starting_after = String(row.after);
      }
      assert.deepEqual([...u.searchParams].sort(),Object.entries(query).concat((row.include ?? []).map(k=>['include[]',k])).sort());
      calls.push(init.method);
      const stream = ['resume','replay','keyed','suffix'].includes(mode);
      return new Response(stream ? row.wire : row.saved, {
        headers:{'content-type':stream ? 'text/event-stream' : 'application/json'},
      });
    }});
  let cursor = new reader.ResponseStreamCursor(id);
  const params = {beta, toolHistory:history ?? undefined};
  const local = {request:body, responseId:id, toolHistory:params.toolHistory};
  if (root.endsWith('/new')) params.promptVersion = local.promptVersion = structuredClone(row.version);
  if (row.include) {
    local.retrievalInclude = row.include;
    if (mode!=='lookup') params.retrievalInclude = row.include;
  }
  let result, outcome;
  try {
    const resource = JSON.parse(row.saved);
    if (mode === 'direct') result = reader.readResponseResource(resource,local);
    else if (mode==='deliver' && row.source==='scores') {
      assert.deepEqual(reader.responseClientCalls(resource,local),[]);
      result=resource;
    }
    else if (mode === 'deliver') result = row.source === 'answer'
      ? resource : {output:reader.responseClientCalls(resource,local)};
    else if (['live','lookup'].includes(mode)) {
      const events = row.wire.split('\r\n').filter(s=>s.startsWith('data: ')).map(s=>JSON.parse(s.slice(6)));
      const retrieveStored = mode === 'lookup' ? key => sdk.responses.retrieve(key,
        {...(beta ? {beta:true} : {}),...(row.include?.length ? {include:row.include} : {})},
        {maxRetries:0,fetchOptions:{redirect:'error'}}) : undefined;
      result = await reader.readResponseTerminal(events,{...local,cursor,retrieveStored});
    } else if (mode==='cancel') {
      result = await reader.cancelBackgroundResponse(sdk,body,{...params,responseId:id});
    } else if (mode==='get') {
      result = await reader.retrieveStoredResponse(sdk,body,{...params,responseId:id});
    } else if (mode.startsWith('keyed')) {
      result = await reader.recoverStoredResponse(sdk,body,{...params,...(row.source==='pending' ? {} : {responseId:id}),
        key:'k-generation',capabilities:row.capabilities});
    } else {
      if (mode === 'suffix') {
        const prefix = row.prefix.split('\r\n').filter(s=>s.startsWith('data: ')).map(s=>JSON.parse(s.slice(6)));
        try {
          await reader.readResponseTerminal(prefix,{...local,cursor});
          assert.fail('accepted prefix');
        } catch (e) {
          if (!(e instanceof reader.ResponseStreamProtocolError && e.response_id===id &&
                /before a terminal/.test(e.message))) throw e;
        }
        assert.deepEqual([cursor.sequence_number,cursor.terminal],[row.after,false]);
        const auth = {scope:'test',key:Buffer.alloc(32)};
        cursor = reader.ResponseStreamCursor.fromCheckpoint(cursor.checkpoint(auth),{...auth,responseId:id});
      }
      const call = mode!=='replay' ? reader.resumeStoredResponse : reader.replayStoredResponse;
      result = await call(sdk,body,{...params,cursor});
    }
    if (row.source === 'answer') {
      assert.equal(reader.responseStructuredText(result,local),'{"revision": 792}');
    } else if (row.source==='scores') {
      assert.equal(result.output.at(-1).content[0].text,'42');
    } else {
      assert.equal(result.output.length,1);
      assert.equal(result.output[0].call_id,resource.output[0].call_id);
    }
    outcome = 'returned';
  } catch (error) {
    if (error instanceof reader.ResponsePending) {
      assert.equal(row.source,'pending');
      assert.equal(error.response_id,id);
      assert.equal(error.status,row.state);
      outcome='pending';
    } else {
      assert.ok(error instanceof reader.ResponseStreamProtocolError,name+' '+error);
      const known=!(row.source==='pending' && mode==='keyed-json');
      assert.equal(error.response_id,known ? id : undefined,name);
      outcome=error.message;
    }
  }
  assert.deepEqual(body,original);
  assert.equal(cursor.response_id,id);
  const early=['lookup','suffix'].includes(mode) && !calls.length && cursor.sequence_number===null && outcome!=='returned';
  assert.deepEqual(calls, early || ['live','direct','deliver'].includes(mode)
    ? [] : (mode==='cancel'||mode.startsWith('keyed')) ? ['POST'] : ['GET'],name);
  results[name] = [calls,outcome,cursor.terminal,cursor.sequence_number];
}
console.log(JSON.stringify({tag:'node-'+version,node:results}));

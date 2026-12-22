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
  const {id,mode,beta,body,after} = row;
  const calls = [];
  const sdk = new OpenAI({baseURL:'https://q4t.invalid/v1',apiKey:'fixture',maxRetries:0,
    fetch:async (url, init) => {
      const u = new URL(url);
      assert.equal(u.origin,'https://q4t.invalid');
      assert.equal(init.method,'GET');
      assert.equal(u.pathname,'/v1/responses/'+id);
      const stream = mode !== 'get' && !calls.length;
      const query = {'include[]':row.include[0]};
      if (stream) query.stream = 'true';
      if (beta) query.beta = 'true';
      if (after !== null) query.starting_after = String(after);
      assert.deepEqual([...u.searchParams].sort(),Object.entries(query).sort());
      assert.equal(new Headers(init.headers).get('x-stainless-retry-count'),'0');
      calls.push(stream);
      return new Response(stream ? row.wire : row.saved, {
        headers:{'content-type':stream ? 'text/event-stream' : 'application/json'},
      });
    }});
  const cursor = new reader.ResponseStreamCursor(id,after);
  const params = {beta,retrievalInclude:row.include};
  const options = {request:body,retrievalInclude:row.include};
  let result,outcome;
  try {
    if (['lookup','live','prefix'].includes(mode)) {
      const query = {include:row.include,...(beta ? {beta:true} : {})};
      const opts = {maxRetries:0,fetchOptions:{redirect:'error'}};
      const source = await sdk.responses.retrieve(id,{...query,stream:true},opts);
      result = await reader.readResponseTerminal(source, {
        cursor,...options,retrieveStored:key => sdk.responses.retrieve(key,query,opts),
      });
    } else if (mode === 'get') {
      result = await reader.retrieveStoredResponse(sdk,body,{...params,responseId:id});
    } else {
      result = await reader.resumeStoredResponse(sdk,body,{...params,cursor});
    }
    assert.equal(result.id,id);
    assert.equal(result.status,'completed');
    assert.equal(result.output.length,1);
    assert.equal(result.output[0].content[0].text,'42');
    assert.deepEqual(reader.responseClientCalls(result,options),[]);
    outcome = 'delivered';
  } catch (error) {
    assert.ok(error instanceof reader.ResponseStreamProtocolError, name+' '+error);
    assert.equal(error.response_id,id);
    outcome = error.message;
  }
  if (['lookup','prefix'].includes(mode)) assert.ok([[true],[true,false]].some(
    expected => JSON.stringify(expected) === JSON.stringify(calls)));
  else assert.deepEqual(calls, [mode !== 'get']);
  results[name] = [calls,outcome,cursor.terminal,cursor.sequence_number];
}
console.log(JSON.stringify({tag:'node-'+version,node:results}));

import {isDeepStrictEqual} from 'node:util';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {resolve} from 'node:path';
import {pathToFileURL} from 'node:url';

const [root,pkg]=process.argv.slice(2);
const reader=await import(pathToFileURL(resolve(root,'tools/serve_responses/stream_client.mjs')));
const {default: OpenAI}=await import(pathToFileURL(resolve(pkg,'index.mjs')));
const {version}=JSON.parse(readFileSync(resolve(pkg,'package.json')));
const [rows,history,current]=JSON.parse(readFileSync(0,'utf8'));
const seen=[], node={};
for (const [key,[body,raw]] of Object.entries(rows)) {
  const sdk=new OpenAI({baseURL:'https://q4t.invalid/v1',apiKey:'fixture',maxRetries:0,
    fetchOptions:{redirect:'error'},
    fetch:async (url,init)=>{
      assert.equal(init.redirect,'error');
      assert.equal(new Headers(init.headers).get('x-stainless-retry-count'),'0');
      assert.equal(String(url),'https://q4t.invalid/v1/responses');
      assert.equal(init.method,'POST');
      assert.ok(!seen.includes(key));
      assert.ok(isDeepStrictEqual(JSON.parse(init.body),body));
      seen.push(key);
      return new Response(raw,{headers:{'content-type':'application/json'}});
    }});
  const value=await sdk.responses.create(body);
  const opts={request:body,responseId:JSON.parse(raw).id,toolHistory:history[key]??undefined};
  if (['first','second'].includes(key)) {
    const calls=reader.responseClientCalls(value,opts);
    assert.equal(calls.length,1);
    const [call]=calls;
    assert.equal(call.name,'read');
    const path=JSON.parse(call.arguments).path;
    assert.equal(path,key==='first'?'release.csv':'ack');
    const next=rows[key==='first'?'second':'stored'][0];
    const results=new Map([[call.call_id,next.input[0].output]]);
    try {
      const outputs=reader.responseToolOutputs(value,results,opts);
      assert.ok(isDeepStrictEqual(outputs,next.input));
      assert.ok(isDeepStrictEqual(reader.verifiedResponseToolSubmission(value,results,next,opts),next));
      node[key]=path;
    } catch (error) {
      assert.ok(!current && key==='second' && error instanceof reader.ResponseStreamProtocolError &&
        error.message==='Missing original program declaration');
      node[key]='missing';
    }
  } else {
    assert.deepEqual(JSON.parse(reader.responseStructuredText(value,opts)),{declared:219});
    node[key]=219;
  }
}
assert.deepEqual(seen,Object.keys(rows));
console.log(JSON.stringify({tag:'node-'+version,node}));

/** Test both native revivers and the missing-source fallback in isolated processes. */
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {resolve} from 'node:path';
import {pathToFileURL} from 'node:url';
const [root,pkg,legacy] = process.argv.slice(2);
const {default:OpenAI} = await import(pathToFileURL(resolve(pkg,'index.mjs')));
const api = await import(pathToFileURL(resolve(root,'tools/serve_responses/stream_client.mjs')));
const {version} = JSON.parse(readFileSync(resolve(pkg,'package.json')));
const {rows,capabilities} = JSON.parse(readFileSync(0,'utf8'));
if (legacy) {
  const parse = JSON.parse;
  JSON.parse = (s,reviver) => parse(s,reviver && function (k,v) {return reviver.call(this,k,v);});
}
const results={}, sent=[];
let row, stream;
const client = new OpenAI({baseURL:'https://q4t.invalid/v1', apiKey:'fixture',maxRetries:1,
  fetch:async (url,opts) => {
    const u = new URL(url);
    assert.equal(u.origin,'https://q4t.invalid');
    sent.push([opts.method,u.pathname+u.search,new Headers(opts.headers).get('idempotency-key'),
      opts.body ? JSON.parse(opts.body) : null]);
    return new Response(row.raw,{headers:{'content-type':stream ? 'text/event-stream':'application/json'}});
  }});
for (row of rows) {
  sent.length=0;
  const {action,request,id:responseId,beta} = row;
  stream = ['stream','resume'].includes(action);
  const cursor = action==='resume' ? new api.ResponseStreamCursor(responseId,row.position) : null;
  const lookup = {key:'original',capabilities};
  let stage='read';
  try {
    if (action==='append') {
      const data=await api.recoverStoredWrite(client,row.target,request,{...lookup,storedToolItems:row.saved});
      assert.equal(data.data[0].id,responseId);
    } else {
      const data = await (cursor ? api.resumeStoredResponse(client,request,{cursor,beta}) :
        ['recover','stream'].includes(action) ? api.recoverStoredResponse(client,request,{...lookup,beta}) :
        action==='retrieve' ? api.retrieveStoredResponse(client,request,{responseId,beta}) :
        api.cancelBackgroundResponse(client,request,{responseId,beta}));
      assert.equal(data.id,responseId);
      assert.equal(data.status,'completed');
      if (row.results) {
        stage='assemble';
        assert.deepEqual(api.responseToolOutputs(data,new Map(Object.entries(row.results)),{request,responseId}),row.items);
      } else if (row.structured) {
        assert.equal(api.responseStructuredText(data,{request}),'{"n":42}');
      } else assert.equal(data.output[0].content[0].text.trim(),'42');
    }
    stage='ok';
  } catch (e) {
    if (!(e instanceof api.ResponseStreamProtocolError)) throw e;
  }
  assert.equal(sent.length,1);
  assert.equal(client.maxRetries,1);
  results[row.name]=[stage,sent[0],cursor?.sequence_number ?? null,cursor?.terminal ?? null];
}
console.log(JSON.stringify({version,node:results}));

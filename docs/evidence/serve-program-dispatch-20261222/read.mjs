import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {resolve} from 'node:path';
import {pathToFileURL} from 'node:url';

const [root,pkg]=process.argv.slice(2);
const reader=await import(pathToFileURL(resolve(root,'tools/serve_responses/stream_client.mjs')));
const {default: OpenAI}=await import(pathToFileURL(resolve(pkg,'index.mjs')));
const {version}=JSON.parse(readFileSync(resolve(pkg,'package.json')));
const plan=JSON.parse(readFileSync(0,'utf8'));
const results={};
for (const [name,row] of Object.entries(plan)) {
  const {events,history}=row;
  const resource=events.at(-1).response;
  const {id}=resource;
  for (const route of ['json','sse','lookup']) {
    const body=structuredClone(row.request);
    if (route==='json') {
      delete body.stream;
      delete body.stream_options;
    }
    const methods=[];
    const sdk=new OpenAI({baseURL:'https://q4t.invalid/v1',apiKey:'fixture',maxRetries:0,
      fetchOptions:{redirect:'error'},
      fetch:async (url,init)=>{
        assert.equal(init.redirect,'error');
        assert.equal(new Headers(init.headers).get('x-stainless-retry-count'),'0');
        if (init.method==='GET') {
          assert.equal(route,'lookup');
          assert.deepEqual(methods,['POST']);
          assert.equal(String(url),'https://q4t.invalid/v1/responses/'+id);
          methods.push('GET');
          return Response.json(resource);
        }
        assert.equal(String(url),'https://q4t.invalid/v1/responses');
        assert.equal(init.method,'POST');
        assert.deepEqual(methods,[]);
        assert.deepEqual(JSON.parse(init.body),body);
        methods.push('POST');
        if (route==='json') return Response.json(resource);
        const frames=route==='sse'?events:events.slice(0,-1);
        const wire=frames.map(e=>'event: '+e.type+'\r\ndata: '+JSON.stringify(e)+'\r\n\r\n').join('');
        return new Response(wire,{headers:{'content-type':'text/event-stream'}});
      }});
    const cursor=new reader.ResponseStreamCursor(id);
    const options={request:body,toolHistory:history??undefined};
    const source=await sdk.responses.create(body);
    let status,stage='read';
    if (route==='lookup') {
      options.retrievalInclude=[];
      options.retrieveStored=key=>sdk.responses.retrieve(key);
    }
    try {
      const reply=route==='json'?reader.readResponseResource(source,{...options,responseId:id}):
        await reader.readResponseTerminal(source,{...options,cursor});
      assert.equal(reply.id,id);
      assert.equal(reply.status,resource.status);
      stage='select';
      const verify={request:body,responseId:id,toolHistory:history};
      const calls=reader.responseClientCalls(reply,verify);
      if (reply.status==='completed') {
        assert.deepEqual(calls.map(c=>c.call_id),['call_follow']);
        verify.confirmedCallIds=row.confirmed;
        verify.conversationId=row.conversation;
        const values=new Map(Object.entries(row.results));
        stage='assemble';
        assert.deepEqual(reader.responseToolOutputs(reply,values,verify),[row.expected]);
        stage='verify';
        const checked=reader.verifiedResponseToolSubmission(reply,values,row.submitted,verify);
        assert.deepEqual(checked,row.submitted);
        assert.notEqual(checked,row.submitted);
        status='verified';
      } else {
        assert.deepEqual(calls,[]);
        status=reply.status;
      }
    } catch (error) {
      if (!(error instanceof reader.ResponseStreamProtocolError)) throw error;
      assert.equal(error.response_id,id);
      status=stage+': '+error.message;
    }
    assert.equal(methods[0],'POST');
    results[name+'/'+route]=[status,cursor.terminal,cursor.sequence_number,methods.length-1];
  }
}
console.log(JSON.stringify({tag:'node-'+version,node:results}));

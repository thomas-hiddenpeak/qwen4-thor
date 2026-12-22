import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {resolve} from 'node:path';
import {pathToFileURL} from 'node:url';

const [root,pkg]=process.argv.slice(2);
const reader=await import(pathToFileURL(resolve(root,'tools/serve_responses/stream_client.mjs')));
const {default: OpenAI}=await import(pathToFileURL(resolve(pkg,'index.mjs')));
const {version}=JSON.parse(readFileSync(resolve(pkg,'package.json')));
const data=JSON.parse(readFileSync(0,'utf8'));
const {request:body, initial, parent, id, revision:expected}=data;
const [program, child]=parent.output;
const binding={request:initial,responseId:parent.id};
assert.deepEqual(reader.responseClientCalls(parent,binding),[child]);
const proof=new Map([[child.call_id,JSON.stringify({revision:expected}).replace(':',': ')]]);
assert.deepEqual(reader.verifiedResponseToolSubmission(parent,proof,body,binding),body);

function parsed(reply) {
  return [reply.status,reply.output_parsed?.revision ?? null];
}

function confirm(reply,request) {
  const text=reader.responseStructuredText(reply,{request,responseId:id});
  if (text == null) return 'withheld';
  // This exact workflow authorizes one program followed by assistant messages.
  if (!reply.output.length || reply.output.slice(1).some(
    item=>item.type!=='message' || item.role!=='assistant')) return 'program-conflict';
  const result=reply.output[0];
  if (result.type!=='program_output'||result.status!=='completed'||result.call_id!==program.call_id||
      result.result!==String(expected)) return 'program-conflict';
  // The reader has already checked unique keys and the original integer token.
  return Number.isSafeInteger(expected) && JSON.parse(text).revision===expected?'delivered':'answer-conflict';
}

const results={};
for (const [name,row] of Object.entries(data.plan)) {
  for (const mode of ['parse','stream','json','events']) {
    const high=['parse','stream'].includes(mode);
    const stream=['stream','events'].includes(mode);
    if ((row.stream_only && !stream) || (row.lookup && mode!=='events')) continue;
    const target=structuredClone(body);
    if (!stream) {
      delete target.stream;
      delete target.stream_options;
    }
    const request=structuredClone(target);
    if (high) delete request.stream;
    let posted,gets=0;
    const disconnect=new Error('fixture disconnect');
    const sdk=new OpenAI({baseURL:'https://q4t.invalid/v1',apiKey:'fixture',maxRetries:0,
      fetchOptions:{redirect:'error'},
      fetch:async (url,init)=>{
        assert.equal(init.redirect,'error');
        assert.equal(new Headers(init.headers).get('x-stainless-retry-count'),'0');
        if (init.method==='GET') {
          assert.ok(row.lookup && posted && gets===0);
          assert.equal(String(url),'https://q4t.invalid/v1/responses/'+id);
          gets++;
          return Response.json(row.saved);
        }
        assert.equal(String(url),'https://q4t.invalid/v1/responses');
        assert.equal(init.method,'POST');
        assert.equal(posted,undefined);
        posted=JSON.parse(init.body);
        assert.deepEqual(posted,target);
        const wire=row.events.map(e=>'event: '+e.type+'\r\ndata: '+JSON.stringify(e)+'\r\n\r\n').join('');
        let chunk;
        const body=name==='drop'?new ReadableStream({
          pull(controller) {
            if (chunk) controller.error(disconnect);
            else controller.enqueue(chunk=new TextEncoder().encode(wire));
          }
        }):wire;
        return new Response(stream?body:JSON.stringify(row.saved),{
          headers:{'content-type':stream?'text/event-stream':'application/json'},
        });
      }});
    const cursor=new reader.ResponseStreamCursor(id);
    let raw=null,checked;
    try {
      const sdkReply=mode==='stream'?sdk.responses.stream(request):
        await (mode==='parse'?sdk.responses.parse(request):sdk.responses.create(request));
      const options={cursor,request:target};
      if (row.lookup) {
        options.retrievalInclude=[];
        options.retrieveStored=key=>sdk.responses.retrieve(key,{},{maxRetries:0,fetchOptions:{redirect:'error'}});
      }
      const terminal=stream?await reader.readResponseTerminal(sdkReply,options):sdkReply;
      if (mode==='stream') {
        raw=parsed(await sdkReply.finalResponse());
      }
      if (mode==='parse') raw=parsed(terminal);
      checked=confirm(terminal,target);
    } catch (error) {
      if (error===disconnect && name==='drop') {
        checked='disconnect:'+error.name;
      } else if (error instanceof reader.ResponseStreamProtocolError) {
        assert.equal(error.response_id,id);
        checked=error.message;
      } else {
        const prose=name==='prose' && mode==='parse' && error instanceof SyntaxError &&
          error.message.includes('Checking');
        const trailing=name==='after-terminal' && mode==='stream' &&
          error.message==='Unhandled response stream event: unknown';
        if (!posted || !(prose || trailing)) throw error;
        checked='sdk:'+error.name;
      }
    }
    assert.deepEqual(posted,target);
    assert.equal(gets,row.lookup && name!=='drop'?1:0);
    results[name+'/'+mode]=[raw,checked,cursor.terminal,cursor.sequence_number,false,gets];
  }
}
console.log(JSON.stringify({tag:'node-'+version,node:results}));

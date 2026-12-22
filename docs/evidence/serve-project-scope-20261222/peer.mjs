/** Real SDK with an in-memory transport. Never put API keys in the report. */
import { strict as assert } from 'node:assert';
import { readFileSync } from 'node:fs';
import { resolve, join } from 'node:path';
import { pathToFileURL } from 'node:url';

const {ResponsesReleaseLookup} = await import(pathToFileURL(resolve('tools/examples/js/response_project_receipt.mjs')));
const dir=process.argv[2];
const {default:OpenAI}=await import(pathToFileURL(join(dir,'index.mjs')));
const {version}=JSON.parse(readFileSync(join(dir,'package.json')));
const {settings,events,directory,caps,call,answer,turn,fault,first}=JSON.parse(readFileSync(0,'utf8'));
const sends=[];
let rotated=false;
function rotate(phase) {
  if (phase!==fault) return;
  if (phase==='call') api.apiKey='changed';
  else if (phase==='end') api.organization='changed';
  else api.project='changed';
  rotated=true;
}
const api=new OpenAI({apiKey:'sample-credential',baseURL:'https://q4t.invalid/v1',
  fetch:async (target,init)=>{
    const uri=new URL(target),headers=new Headers(init.headers);
    assert.equal(uri.origin,'https://q4t.invalid');
    assert.equal(uri.search,settings.beta?'?beta=true':'');
    assert.equal(init.redirect,'error');
    assert.equal(headers.get('x-stainless-retry-count'),'0');
    assert.equal(headers.get('authorization'),'Bearer sample-credential');
    assert.ok(!headers.has('openai-project')&&!headers.has('openai-organization'));
    if (init.method==='GET') {
      assert.equal(turn,'resume');
      assert.equal(uri.pathname,'/v1/responses/'+answer.id);
      sends.push('get');
      return Response.json(answer);
    }
    assert.equal(uri.pathname,'/v1/responses');
    assert.equal(init.method,'POST');
    const body=JSON.parse(init.body), info=body.metadata;
    assert.equal(headers.get('idempotency-key'),info.job+'-'+info.turn);
    if (body.q4t_replay_only) {
      assert.equal(turn,'resume');
      assert.deepEqual(body,{...first[info.turn],q4t_replay_only:true});
      sends.push(info.turn+'-lookup');
    } else {
      assert.ok(!first[info.turn]);
      first[info.turn]=body;
      sends.push(info.turn);
    }
    rotate(info.turn);
    if (!body.stream) return Response.json({...call,metadata:info});
    assert.equal(body.input[0].call_id,call.output[0].call_id);
    for (const row of events) if (row.response) row.response.metadata=info;
    const wire=events.map(e=>'data: '+JSON.stringify(e)+'\n\n').join('');
    let sent=false;
    return new Response(new ReadableStream({pull(controller) {
      if (!sent) {
        sent=true;
        controller.enqueue(Buffer.from(wire));
      } else {
        rotate('end');
        controller.close();
      }
    }},{highWaterMark:0}),{headers:{'content-type':'text/event-stream'}});
  }});
const app=new ResponsesReleaseLookup(directory,api,settings);
let result;
try {
  const pending=app[turn]({capabilities:caps});
  if(fault==='cache') setImmediate(()=>rotate('cache'));
  const proof=await pending;
  result=proof.publication_revision;
} catch (error) {
  if (!rotated || !/scope changed|identity changed/.test(error.message)) throw error;
  result='stopped';
}
assert.equal(rotated,!!fault);
console.log(JSON.stringify({sends,first,version,result}));

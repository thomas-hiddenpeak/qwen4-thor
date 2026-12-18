import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {pathToFileURL} from 'node:url';
import {loadSdk} from '../../../tools/serve_protocol/sdk.mjs';

const [root, directory, version] = process.argv.slice(2);
const {OpenAI} = loadSdk(directory, version);
const reader = await import(pathToFileURL(root+'/eval_client.mjs'));
const {rows, request, key, caps} = JSON.parse(readFileSync(0,'utf8'));
const sent = [], results = [];
let response;
const client = new OpenAI({apiKey:'test', baseURL:'https://q4t.invalid/v1', maxRetries:0,
  fetch:async (url,init)=>{
    const headers = new Headers(init.headers);
    sent.push([init.method,String(url),headers.get('x-stainless-retry-count')]);
    if (init.method==='POST') {
      assert.equal(headers.get('idempotency-key'),key);
      assert.deepEqual(JSON.parse(init.body),{...request,q4t_replay_only:true});
    }
    return Response.json(response);
  }});
for (const {name,run,route} of rows) {
  const {eval_id,id,run_id,object} = run;
  const suffix = run_id?'/'+run_id+'/output_items':'';
  const path = '/v1/evals/'+eval_id+'/runs'+suffix+(route==='detail'?'/'+id:'');
  response = route==='list'?{object:'list',data:[run],first_id:id,last_id:id,has_more:false}:run;
  sent.length = 0;
  let outcome;
  try {
    const api = client.evals.runs;
    const value = route==='detail' ?
      await reader.readEvalResource(object,run_id ? api.outputItems.retrieve(id,{eval_id,run_id}) :
        api.retrieve(id,{eval_id})) : route==='list' ?
      await reader.readEvalPage(object,run_id ? api.outputItems.list(run_id,{eval_id}) :
        api.list(eval_id),run_id?{eval_id,run_id}:{eval_id}) :
      await reader.recoverEvalWrite(client,path,request,{key,capabilities:caps});
    assert.deepEqual(value,response);
    outcome = 'same';
  } catch (e) {
    if (!(e instanceof TypeError && e.message.startsWith('Invalid Evals response field '))) throw e;
    outcome = 'rejected';
  }
  assert.deepEqual(sent,[[route==='lookup'?'POST':'GET','https://q4t.invalid'+path,'0']],name);
  results.push([name,outcome]);
}
console.log(JSON.stringify({version,async_:results}));

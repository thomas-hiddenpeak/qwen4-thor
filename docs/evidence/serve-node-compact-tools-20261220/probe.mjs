import fs from 'node:fs';
import path from 'node:path';
import {pathToFileURL} from 'node:url';
import {createHash} from 'node:crypto';
import assert from 'node:assert/strict';

const [pkg,reader,cases] = process.argv.slice(2);
const {default:OpenAI} = await import(pathToFileURL(path.join(pkg,'index.mjs')));
const {readCompactWindow,ResponseStreamProtocolError} = await import(pathToFileURL(reader));
const digest = body => createHash('sha256').update(JSON.stringify(body)).digest('hex');
const results = {};
const rows = JSON.parse(fs.readFileSync(cases));
for (const row of rows) {
  const sent = [];
  const url = '/responses/compact'+(row.query ? '?'+row.query : '');
  const sdk = new OpenAI({apiKey:'fixture', baseURL:'https://q4t.invalid/v1', maxRetries:0,
    fetch: async (input, options) => {
      const body = JSON.parse(options.body);
      const first = !sent.length;
      const endpoint = new URL(input);
      assert.equal(endpoint.origin,'https://q4t.invalid');
      const route = endpoint.pathname+endpoint.search;
      assert.equal(route,'/v1'+(first ? url : '/responses'));
      assert.equal(options.method,'POST');
      if (first) assert.equal(options.redirect,'error');
      assert.deepEqual(body,first ? row.request : row.resume ?? {model:row.request.model,input:row.window.output,store:false});
      sent.push([route,digest(body)]);
      return Response.json(first ? row.window : row.reply ?? {marker:'offline'}, {headers:{'x-request-id':'local'}});
    }});
  let value;
  try {
    const opts = {maxRetries:0,fetchOptions:{redirect:'error'}};
    const request = row.query ? sdk.post(url,{...opts,body:row.request}) : sdk.responses.compact(row.request, opts);
    value = await readCompactWindow(request);
  } catch (e) {
    if (!(e instanceof ResponseStreamProtocolError) || row.valid) { console.error(row.key); throw e; }
    assert.equal(sent.length,1);
    results[row.key] = {sent,status:'rejected'};
    continue;
  }
  assert.equal(row.valid,true,row.key);
  assert.deepEqual(value,row.window);
  const body = row.resume ? {...row.resume, input:[...value.output,...row.resume.input.slice(value.output.length)]}
                          : {model:row.request.model,input:value.output,store:false};
  const answer = await sdk.post('/responses',{body,maxRetries:0,fetchOptions:{redirect:'error'}});
  assert.deepEqual(answer, row.reply ?? {marker:'offline'});
  assert.equal(sent.length,2);
  results[row.key] = {sent,status:'sent',window:digest(value)};
}

const negative = {};
const example = await import(pathToFileURL(process.argv[5]));
for (const beta of [false,true]) {
  const tag = beta ? 'beta' : 'standard';
  const {window,request} = rows.find(r=>r.key===tag+'/original');
  const path = '/v1/responses/compact'+(beta?'?beta=true':'');
  const calls = [];
  const sdk = new OpenAI({apiKey:'fixture',baseURL:'https://q4t.invalid/v1',
    fetch:async(input,options)=>{
      const first = calls.length===0;
      assert.equal(new URL(input).pathname+new URL(input).search, first ? path : '/v1/responses');
      assert.equal(options.redirect,'error');
      assert.deepEqual(JSON.parse(options.body), first ? {input:request.input,model:request.model} :
                       {model:request.model,input:window.output,store:false});
      calls.push(first ? path : '/v1/responses');
      return Response.json(first ? window : {marker:'offline'});
    }});
  const result = await example.continueCompact(sdk,request.model,request.input,beta);
  const ids = window.output.filter(i=>i.role==='user').map(i=>i.id);
  assert.ok(ids.length);
  assert.deepEqual(result,{ids,answer:{marker:'offline'}});
  assert.deepEqual(calls,[path,'/v1/responses']);
  const text = JSON.stringify(window), json = {'content-type':'application/json'};
  const bad = [
    ['partial',text,206,json], ['range',text,200,{...json,'content-range':'bytes 1-2/2'}],
    ['length',text,200,{...json,'content-length':'1'}], ['mime',text,200,{'content-type':'text/plain'}],
    ['duplicate',text.replace('"object":','"object":"other","object":'),200,json],
    ['utf8',Buffer.from([0xff]),200,json], ['truncated',text.slice(0,-1),200,json],
    ['empty',JSON.stringify({...window,output:[]}),200,json],
    ['usage',JSON.stringify({...window,usage:null}),200,json],
    ['invalid',JSON.stringify({...window,output:window.output.slice(0,-1)}),200,json],
    ['precision',text.replace(/"input_tokens":(\d+)/,'"input_tokens":$1.00000000000000001'),200,json],
    ['policy',JSON.stringify({...window,image:{}}),200,json],
    ['phase',JSON.stringify({...window,output:[{...window.output[0],phase:'commentary'},...window.output.slice(1)]}),200,json],
    ['orphan',JSON.stringify({...window,output:[
      {type:'local_shell_call_output',id:'orphan',call_id:'local',output:'ok'},...window.output]}),200,json],
    ...[400,401,429,502].map(status=>['http-'+status,JSON.stringify({error:{message:'test'}}),status,json]),
  ];
  for (const [name,raw,status,headers] of bad) {
    let count = 0;
    const client = new OpenAI({apiKey:'fixture', baseURL:'https://q4t.invalid/v1', maxRetries:2,
      fetch:async(input,options)=>{
        ++count;
        assert.equal(new URL(input).pathname+new URL(input).search,path);
        assert.equal(options.redirect,'error');
        return new Response(raw,{status,headers});
      }});
    await assert.rejects(example.continueCompact(client,request.model,request.input,beta), e=>
      status>=400 ? e.status===status : e instanceof ResponseStreamProtocolError);
    assert.equal(count,1,name);
    negative[tag+'/'+name] = {path,status,count};
  }
}
console.log(JSON.stringify({results,negative}));

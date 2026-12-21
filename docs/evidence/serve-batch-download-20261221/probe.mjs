import assert from 'node:assert/strict';
import {createHash} from 'node:crypto';
import {readFileSync} from 'node:fs';
import {resolve} from 'node:path';
import {pathToFileURL} from 'node:url';
const fromPath = path => import(pathToFileURL(resolve(path)));
assert.equal('node-'+JSON.parse(readFileSync(resolve(process.argv[2],'package.json'))).version,process.argv[3]);
const {default:OpenAI}=await fromPath(process.argv[2]+'/index.mjs');
const {readBatchResults,readBatchGeneration}=await fromPath('tools/serve_responses/batch_results.mjs');
const read=name=>readFileSync('docs/evidence/serve-batch-business-20261111/'+name);
const batch=JSON.parse(read('chat-poll-6.wire'));
const files=['output','error'].map(lane=>{
 const chunks=read('chat-'+lane+'.wire');
 const file={id:batch[lane+'_file_id'],bytes:chunks.length,object:'file',status:'processed',created_at:batch.completed_at,expires_at:batch.completed_at+2592000,purpose:'batch_output',filename:batch.id+(lane==='output'?'_output.jsonl':'_errors.jsonl')};
 return {file,chunks};
});
const {input_file_id,endpoint,completion_window}=batch;
const request={input_file_id,endpoint,completion_window};
const inputBytes=read('chat-input.jsonl');
const prefix='/receipt/v1';
const urls=[prefix+'/batches/'+batch.id,...files.map(f=>prefix+'/files/'+f.file.id)];
urls.push(...urls.slice(1).map(p=>p+'/content'));
const out={};
let sent,fault;
const client=new OpenAI({apiKey:'fixture',baseURL:'https://fixture.invalid/receipt/v1',maxRetries:2,fetch:async(url,init)=>{
 const u=new URL(url),idx=sent.length;
 sent.push([init.method,u.pathname+u.search]);
 assert.equal(u.origin,'https://fixture.invalid');
 assert.equal(init.redirect,'error');
 const headers=new Headers(init.headers);
 assert.equal(headers.get('idempotency-key'),null);
 assert(idx<5);
 if(idx===2&&fault==='missing'||idx===4&&fault==='expired')return Response.json({error:{message:'gone'}},{status:idx===2?404:410,headers:{'x-should-retry':'true'}});
 if(idx<3)return Response.json(idx===0?batch:files[idx-1].file);
 assert.equal(headers.get('accept-encoding'),'identity');
 let bytes=Buffer.from(files[idx-3].chunks);
 const size=bytes.length;
 if(idx===4&&fault==='truncated')bytes=bytes.subarray(0,size-1);
 if(idx===4&&fault==='malformed')bytes=Buffer.from(bytes.toString().replace('chat-1','chat-0'));
 if(idx===4&&fault==='digest')bytes[size-5]^=1;
 let part=0;
 return new Response(new ReadableStream({pull(c){
  if(part===0)c.enqueue(bytes.subarray(0,13));
  else if(part===1)c.enqueue(bytes.subarray(13));
  else if(idx===4&&fault==='late')c.error(new Error('late loss'));
  else c.close();
  part++;
 }}),{headers:{'content-type':'application/octet-stream','content-length':String(size)}});
}});
for(const [scenario,count] of Object.entries({ok:5,missing:3,expired:5,truncated:5,digest:5,late:5,limit:3,partial:3,extra:3,'wrong-input':0,'bad-mode':0,malformed:5,first:5,again:5})){
 sent=[];fault=scenario;
 let result;
 let content=[];
 try{
  const digest=bytes=>createHash('sha256').update(bytes).digest('hex');
  const first=['first','malformed','late','expired','truncated','missing'].includes(fault);
  let pins=first?'from_origin':Object.fromEntries(files.map(f=>[f.file.id,digest(f.chunks)]));
  if(fault==='partial'||fault==='extra')delete pins[files[1].file.id];
  if(fault==='extra')pins['file_'+'a'.repeat(32)]='0'.repeat(64);
  if(fault==='bad-mode')pins=null;
  const size=files.reduce((s,f)=>s+f.chunks.length,0);
  const snap=await readBatchResults(client,request,{batchId:batch.id,inputBytes,
   inputSha256:fault==='wrong-input'?'0'.repeat(64):digest(inputBytes),fileDigests:pins,maxBytes:size-Number(fault==='limit')});
  content=snap.files;
  assert.equal(snap.verification,first?'from_origin':'pinned');
  assert.deepEqual(content.map(f=>f.sha256),files.map(f=>digest(f.chunks)));
  const [a,b]=snap.rows;
  const value=readBatchGeneration(a,{inputLine:inputBytes.subarray(0,a.input_bytes),resultLine:content[0].chunks});
  assert.equal(value.message.content,'42');assert.equal(b.status_code,502);
  result='ok';
 }catch(e){result=e.constructor.name;}
 out[fault]=[result,sent.length,content.length];
 assert.deepEqual(sent,urls.slice(0,count).map(p=>['GET',p]));
 assert.equal(result==='ok',['ok','first','again'].includes(fault),fault+' '+result);
}
console.log(JSON.stringify(out));

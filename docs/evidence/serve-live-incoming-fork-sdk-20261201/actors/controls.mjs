import assert from 'node:assert/strict';
import {createHash} from 'node:crypto';
import {readFileSync} from 'node:fs';
import {resolve} from 'node:path';
import {pathToFileURL} from 'node:url';
const a=JSON.parse(readFileSync(0,'utf8'));
const sdk=resolve(process.argv[2]);
assert.equal(a.sdk,'node-'+JSON.parse(readFileSync(resolve(sdk,'package.json'))).version);
const {default: OpenAI}=await import(pathToFileURL(resolve(sdk,'index.mjs')).href);
const uri=new URL(a.base);
assert.ok(uri.protocol==='https:' && uri.hostname==='127.0.0.1' && uri.port && uri.pathname==='/v1' && !uri.search);
const {family,action:op}=a;
assert.ok(['live/fork','live/accept','realtime/accept','realtime/refer'].includes(family+'/'+op));
assert.match(a.id,family==='live'?/^live_[a-zA-Z0-9_-]+$/:/^rtc_[a-zA-Z0-9_-]+$/);
const route=(family==='live'?'/live/sessions/':'/realtime/calls/')+a.id+'/'+op;
const sha=b=>createHash('sha256').update(b).digest('hex');
const rows=[];
const client=new OpenAI({apiKey:a.key,baseURL:a.base,maxRetries:0,timeout:15000,
  fetch:async(input,init)=>{
    const req=new Request(input,init);
    assert.equal(req.method,'POST'); assert.equal(req.url,a.base+route);
    assert.equal(req.headers.get('authorization'),'Bearer '+a.key);
    const request=Buffer.from(await req.clone().arrayBuffer());
    assert.deepEqual(JSON.parse(request),a.body);
    const response=await fetch(req); const raw=Buffer.from(await response.clone().arrayBuffer());
    assert.ok(raw.length<=98304 && !raw.includes(a.key));
    rows.push({family,action:op,role:a.role,method:req.method,path:new URL(req.url).pathname,query:new URL(req.url).search.slice(1),
               lang:req.headers.get('x-stainless-lang'),version:req.headers.get('x-stainless-package-version'),
               trace:response.headers.get('x-request-id'),status:response.status,bytes:raw.length,
               request_sha256:sha(request),reply_sha256:sha(raw),data:raw.length?JSON.parse(raw):null});
    return response;
  }});
const resource=family==='live'?client.live?.sessions:client.realtime.calls;
const mode=typeof resource?.[op]==='function'?'resource':'generic';
try {
  const request=mode==='resource'?resource[op](a.id,a.body):client.post(route,{body:a.body});
  const {data,response}=await request.withResponse(); assert.ok([200,201].includes(response.status));
  if(op==='fork') assert.deepEqual(data,rows[0].data);
  else {assert.equal(data,undefined); assert.equal(response.headers.get('content-length'),'0');}
} catch(e) {
  if(!Number.isInteger(e.status)) throw e;
  assert.ok(e.status>=400 && e.status<600); assert.equal(e.status,rows[0].status);
}
assert.equal(rows.length,1); const {data,...row}=rows[0];
row.sdk=a.sdk; row.mode=mode; row.error=row.status>=400?data.error.code:null;
if(row.error!==null) assert.match(row.error,/^[a-z0-9_]{1,80}$/);
process.stdout.write(JSON.stringify({row,created:row.status===201?data:null})+'\n');

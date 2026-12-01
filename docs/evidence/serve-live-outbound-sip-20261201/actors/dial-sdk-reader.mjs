import assert from 'node:assert/strict';
import {createHash} from 'node:crypto';
import {readFileSync} from 'node:fs';
import {resolve} from 'node:path';
import {pathToFileURL} from 'node:url';
const a = JSON.parse(readFileSync(0,'utf8'));
const sdk = resolve(process.argv[2]);
const version = JSON.parse(readFileSync(resolve(sdk,'package.json'))).version;
assert.equal(a.sdk,'node-'+version);
const {default: OpenAI} = await import(pathToFileURL(resolve(sdk,'index.mjs')).href);
const url = new URL(a.base);
assert.equal(url.protocol,'https:'); assert.equal(url.hostname,'127.0.0.1');
assert.equal(url.pathname,'/v1'); assert.ok(url.port);
const op = a.action; assert.ok(['create','refer','hangup'].includes(op));
if (op !== 'create') assert.match(a.id,/^live_[a-f0-9]{32}$/);
const path = '/live/sessions' + (op==='create'?'':'/'+a.id+'/'+op);
const sha = b=>createHash('sha256').update(b).digest('hex');
const rows=[];
const client=new OpenAI({apiKey:a.key,baseURL:a.base,maxRetries:0,timeout:8000,
  fetch:async(input,init)=>{
    const req=new Request(input,init);
    assert.equal(req.method,'POST'); assert.equal(req.url,a.base+path);
    assert.equal(req.headers.get('authorization'),'Bearer '+a.key);
    const body=Buffer.from(await req.clone().arrayBuffer());
    assert.deepEqual(body.length?JSON.parse(body):{},a.body);
    const r=await fetch(req); const raw=Buffer.from(await r.clone().arrayBuffer());
    assert.ok(raw.length<8192 && !raw.includes(a.key));
    const row={method:req.method,path:new URL(req.url).pathname,query:new URL(req.url).search.slice(1),
      role:a.role,action:op,lang:req.headers.get('x-stainless-lang'),version:req.headers.get('x-stainless-package-version'),
      trace:r.headers.get('x-request-id'),status:r.status,bytes:raw.length,reply_sha256:sha(raw),request_sha256:sha(body)};
    if(raw.length) row.reply=JSON.parse(raw); rows.push(row); return r;
  }});
const resource=op==='create'?client.live:client.live?.sessions;
const mode=typeof resource?.[op]==='function'?'resource':'generic';
try {
  let call;
  if(mode==='generic') call=client.post(path,Object.keys(a.body).length?{body:a.body}:{});
  else if(op==='create') call=resource.create(a.body);
  else if(op==='refer') call=resource.refer(a.id,a.body);
  else call=resource.hangup(a.id);
  const {data,response}=await call.withResponse();
  assert.equal(response.status,a.expected);
  if(op==='create') assert.deepEqual(data,rows[0].reply);
  else {assert.equal(data,undefined); assert.equal(response.headers.get('content-length'),'0');}
} catch(error) {
  if (!Number.isInteger(error.status)) throw error;
  assert.equal(a.expected,404); assert.equal(error.status,404);
}
assert.equal(rows.length,1); assert.equal(rows[0].status,a.expected);
process.stdout.write(JSON.stringify({sdk:a.sdk,mode,...rows[0]})+'\n');

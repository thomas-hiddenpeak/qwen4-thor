import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { createHash } from 'node:crypto';
import { pathToFileURL } from 'node:url';
import { resolve } from 'node:path';
const config=JSON.parse(readFileSync(0,'utf8')), directory=process.argv[2];
const {default: OpenAI}=await import(pathToFileURL(resolve(directory,'index.mjs')).href);
const version=JSON.parse(readFileSync(resolve(directory,'package.json'),'utf8')).version;
let count=0;
const route='/live/sessions/'+config.id+'/content';
const c=new OpenAI({apiKey:config.key,baseURL:config.base,maxRetries:0,
  fetch:(url,options)=>{assert.equal(String(url),config.base+route);assert.equal(options.method,'GET');count++;return fetch(url,options);}});
const req=config.mode==='resource'?c.live.sessions.downloadRecording(config.id):c.get(route);
const res=await req.asResponse();const body=Buffer.from(await res.arrayBuffer());
assert.equal(count,1);assert.equal(res.status,200);assert.equal(res.headers.get('content-type'),'audio/wav');
assert.equal(body.length,Number(res.headers.get('content-length')));assert.equal(body.length,config.bytes);
assert.equal(res.headers.get('retry-after'),null);assert.ok(res.headers.get('x-request-id'));
assert.equal(createHash('sha256').update(body).digest('hex'),config.sha256);
console.log(JSON.stringify({language:'node',sdk:version,mode:config.mode,status:res.status,bytes:body.length,sha256:config.sha256,trace:res.headers.get('x-request-id')}));

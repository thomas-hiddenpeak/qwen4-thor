import assert from 'node:assert/strict';
import {createHash} from 'node:crypto';
import {readFileSync} from 'node:fs';
import {resolve} from 'node:path';
import {pathToFileURL} from 'node:url';

const args=JSON.parse(readFileSync(0, 'utf8'));
const endpoint=new URL(args.base);
assert.equal(endpoint.protocol, 'https:');
assert.equal(endpoint.hostname, '127.0.0.1');
assert.equal(endpoint.pathname, '/v1');
assert.ok(endpoint.port && !endpoint.search && !endpoint.hash && !endpoint.username && !endpoint.password);
assert.ok(['alpha','beta'].includes(args.role) && [200,404].includes(args.expected));
assert.match(args.id,/^rtc_[a-zA-Z0-9_-]+$/);
const installation=resolve(process.argv[2]);
const version=JSON.parse(readFileSync(resolve(installation,'package.json'))).version;
assert.equal(args.sdk,'node-'+version);
const {default:OpenAI}=await import(pathToFileURL(resolve(installation,'index.mjs')).href);
const digest = b => createHash('sha256').update(b).digest('hex');
const rows=[];
const route='/realtime/calls/'+args.id+'/hangup';
const client=new OpenAI({baseURL:args.base, apiKey:args.key, maxRetries:0, timeout:12000,
  fetch:async(input,init)=>{
    const req=new Request(input,init);
    assert.equal(req.method,'POST');
    assert.equal(req.url,args.base+route);
    assert.equal(req.headers.get('authorization'),'Bearer '+args.key);
    const body=Buffer.from(await req.clone().arrayBuffer());
    assert.equal(body.length,0);
    const reply=await fetch(req);
    const raw=Buffer.from(await reply.clone().arrayBuffer());
    assert.ok(raw.length<2048 && !raw.includes(args.key));
    rows.push({sdk:args.sdk,mode:'resource',action:'hangup',role:args.role,
      method:req.method,path:new URL(req.url).pathname,query:new URL(req.url).search.slice(1),
      lang:req.headers.get('x-stainless-lang'),version:req.headers.get('x-stainless-package-version'),
      status:reply.status,trace:reply.headers.get('x-request-id'),bytes:raw.length,
      error:raw.length?JSON.parse(raw).error.code:null, request_sha256:digest(body),reply_sha256:digest(raw)});
    return reply;
  }});
try {
  const result=await client.realtime.calls.hangup(args.id);
  assert.equal(args.expected,200);
  assert.equal(result,undefined);
} catch(error) {
  if (!Number.isInteger(error.status)) throw error;
  assert.equal(error.status,args.expected);
  assert.equal(error.status,404);
  assert.equal(error.code,'not_found');
}
assert.equal(rows.length,1);
const row=rows[0];
assert.equal(row.version,version);
assert.equal(row.status,args.expected);
if(row.status===200) {assert.equal(row.bytes,0); assert.equal(row.error,null);}
else {assert.equal(row.error,'not_found');}
process.stdout.write(JSON.stringify(row)+'\n');

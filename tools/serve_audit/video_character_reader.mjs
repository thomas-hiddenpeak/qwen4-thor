import assert from 'node:assert/strict';
import {createHash} from 'node:crypto';
import {readFileSync,realpathSync} from 'node:fs';
import {resolve} from 'node:path';
import {pathToFileURL} from 'node:url';

const root=realpathSync(process.argv[2]);
const plan=JSON.parse(readFileSync(0,'utf8'));
const base=new URL(plan.base);
assert.deepEqual([base.protocol,base.hostname,base.pathname],['https:','127.0.0.1','/v1']);
assert.ok(base.port && !base.search && !base.username && !base.password && !base.hash);
const pkg=JSON.parse(readFileSync(resolve(root,'package.json')));
assert.equal(pkg.name,'openai');assert.equal(plan.sdk,'node-'+pkg.version);
const {default:OpenAI,toFile}=await import(pathToFileURL(resolve(root,'index.mjs')));
const sha=data=>createHash('sha256').update(data).digest('hex');
const clip=readFileSync(plan.clip);
assert.equal(sha(clip),plan.clip_sha256);
const rows=[];
function client(role) {
  return new OpenAI({baseURL:plan.base,apiKey:plan[role],timeout:30000,maxRetries:0,
    fetch:async(url,options)=>{
      if (url==='data:,') return fetch(url,options);
      const request=new Request(url,options);
      const target=new URL(request.url);
      assert.equal(target.origin,base.origin);
      assert.equal(request.headers.get('authorization'),'Bearer '+plan[role]);
      const body=Buffer.from(await request.clone().arrayBuffer());
      assert.ok(body.length<128*1024);
      let form=null;
      if (request.method==='POST') {
        form={};
        for (const [key,value] of await request.clone().formData()) {
          assert.ok(!Object.hasOwn(form,key));
          if (key==='name') {assert.equal(typeof value,'string');form.name=value;}
          else {
            assert.equal(key,'video');
            const bytes=Buffer.from(await value.arrayBuffer());
            form.video={filename:value.name,mime:value.type,bytes:bytes.length,sha256:sha(bytes)};
          }
        }
      } else assert.equal(body.length,0);
      const response=await fetch(request);
      const raw=Buffer.from(await response.clone().arrayBuffer());assert.ok(raw.length<65536);
      rows.push({role,method:request.method,path:target.pathname,query:target.search.slice(1),form,
        sdk_language:request.headers.get('x-stainless-lang'),sdk_version:request.headers.get('x-stainless-package-version'),
        request_bytes:body.length,request_sha256:sha(body),status:response.status,mime:response.headers.get('content-type').split(';')[0],
        trace:response.headers.get('x-request-id'),reply:JSON.parse(raw),reply_sha256:sha(raw)});
      return response;
    }});
}
async function call(f) {
  const before=rows.length;
  try {
    const result=await f();
    assert.equal(rows.length,before+1);Object.assign(rows.at(-1),{accessor:'resource',parsed:result});
    return result;
  } catch(error) {
    if (!Number.isInteger(error.status) || rows.length!==before+1) throw error;
    Object.assign(rows.at(-1),{accessor:'resource',error_status:error.status,error_code:error.code});
    return null;
  }
}
const owner=client('owner'),peer=client('peer');
async function create(name,bytes) {
  const video=await toFile(bytes,'reference.mp4',{type:'video/mp4'});
  return call(()=>owner.videos.createCharacter({name,video}));
}
const asset=await create(plan.name,clip);
assert.ok(asset);assert.equal(asset.name,plan.name);
assert.deepEqual(await call(()=>owner.videos.getCharacter(asset.id)),asset);
assert.equal(await call(()=>peer.videos.getCharacter(asset.id)),null);assert.equal(rows.at(-1).status,404);
if(plan.previous)assert.deepEqual(await call(()=>owner.videos.getCharacter(plan.previous.id)),plan.previous);
if(plan.boundaries) {
  assert.equal(await create('影'.repeat(81),clip),null);assert.equal(rows.at(-1).status,400);
  assert.equal(await create(plan.name,Buffer.from('unplayable')),null);assert.equal(rows.at(-1).status,400);
}
console.log(JSON.stringify({sdk:plan.sdk,asset,rows}));

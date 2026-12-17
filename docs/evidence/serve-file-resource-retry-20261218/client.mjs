import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {resolve} from 'node:path';
import {pathToFileURL} from 'node:url';

const p = JSON.parse(readFileSync(0,'utf8'));
const root = process.argv[2];
const {default: OpenAI} = await import(pathToFileURL(resolve(root,'index.mjs')));
const {version} = JSON.parse(readFileSync(resolve(root,'package.json')));
assert.equal(p.sdk,'node-'+version);
assert.ok(p.url.startsWith('https://127.0.0.1:'));
const data = p.modes.async;
const results = {};
let attempts;
const client = new OpenAI({
  apiKey:p.key, baseURL:p.url+'/v1', maxRetries:2, timeout:8000,
  fetch:async (url,opts)=>{
    const req = new Request(url,{...opts,redirect:'error',duplex:'half'});
    const count = req.headers.get('x-stainless-retry-count');
    assert.equal(count,String(attempts.length));
    assert.ok(attempts.length<2);
    const body = Buffer.from(await req.clone().arrayBuffer()).toString('base64');
    const resp = await fetch(req);
    const reply = await resp.clone().json();
    const stop = resp.headers.get('x-should-retry');
    attempts.push({method:req.method,path:String(url).slice(p.url.length),
      count,content_type:req.headers.get('content-type')||'',body,
      status:resp.status,stop:stop?[stop]:[],reply});
    if (attempts.length===1) {
      await resp.arrayBuffer();
      throw new Error('lost first acknowledgement');
    }
    return resp;
  },
});
async function write(name,submit) {
  attempts = [];
  await assert.rejects(submit(),e=>e.status===409 && e.code==='stored_write_outcome_unknown');
  assert.equal(attempts.length,2,name);
  assert.equal(attempts[0].status,200,JSON.stringify(attempts[0].reply));
  assert.deepEqual(attempts[1].stop,['false']);
  results[name]={code:attempts[1].reply.error.code,attempts};
  return attempts[0].reply;
}
const archive = i=>new File([Buffer.from(data.archives[i],'base64')],'records.zip',
                            {type:'application/zip'});
const s = await write('skill',()=>client.skills.create({files:archive(0)}));
await write('version',()=>client.skills.versions.create(s.id,{files:archive(1)}));
await write('default',()=>client.skills.update(s.id,{default_version:'2'}));
await write('remove_version',()=>client.skills.versions.delete('1',{skill_id:s.id}));
await write('remove_skill',()=>client.skills.delete(s.id));
const box = await write('container',()=>client.containers.create({name:data.name}));
const f = await write('copy',()=>client.containers.files.create(box.id,
  {file:new File([data.text],'release.txt',{type:'text/plain'})}));
await write('remove_copy',()=>client.containers.files.delete(f.id,{container_id:box.id}));
await write('remove_container',()=>client.containers.delete(box.id));
await write('remove_file',()=>client.files.delete(data.file));
console.log(JSON.stringify({version,reports:{async:results}}));

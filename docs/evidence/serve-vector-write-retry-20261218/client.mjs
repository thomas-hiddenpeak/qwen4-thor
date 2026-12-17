import assert from 'node:assert/strict';
import {createHash} from 'node:crypto';
import {readFileSync} from 'node:fs';
import {resolve} from 'node:path';
import {pathToFileURL} from 'node:url';

const p = JSON.parse(readFileSync(0,'utf8'));
const root = process.argv[2];
const {default: OpenAI} = await import(pathToFileURL(resolve(root,'index.mjs')));
const {version} = JSON.parse(readFileSync(resolve(root,'package.json')));
assert.equal(p.sdk,'node-'+version);
assert.ok(p.url.startsWith('https://127.0.0.1:'));
const results = {};
for (const [name,c] of Object.entries(p.cases)) {
  const attempts = [];
  const client = new OpenAI({
    apiKey:p.token, baseURL:p.url+'/v1', maxRetries:2, timeout:6000,
    fetch:async (url,opts)=>{
      assert.equal(String(url),p.url+c.path);
      assert.equal(opts.method,c.method);
      assert.deepEqual(opts.body ? JSON.parse(opts.body) : null,c.body);
      const count = new Headers(opts.headers).get('x-stainless-retry-count');
      assert.equal(count,String(attempts.length));
      assert.ok(attempts.length<2);
      attempts.push({path:c.path,method:opts.method,count,
        sha256:createHash('sha256').update(opts.body||'').digest('hex')});
      if (attempts.length===1) throw new Error('lost before send');
      return fetch(url,{...opts,redirect:'error'});
    },
  });
  const v = client.vectorStores;
  const submit = {
    create:()=>v.create(c.body),
    rename:()=>v.update(p.store,c.body),
    attach:()=>v.files.create(p.store,c.body),
    change:()=>v.files.update(p.file,{vector_store_id:p.store,...c.body}),
    batch:()=>v.fileBatches.create(p.store,c.body),
    detach:()=>v.files.delete(p.file,{vector_store_id:p.store}),
    erase:()=>v.delete(p.store),
  }[name];
  await assert.rejects(submit(),e=>{
    results[name]={attempts,status:e.status,code:e.code,stop:e.headers?.get('x-should-retry')};
    return e.status===409 && e.code==='stored_write_outcome_unknown';
  });
  assert.equal(attempts.length,2);
  assert.equal(results[name].stop,'false');
}
console.log(JSON.stringify({version,reports:{async:results}}));

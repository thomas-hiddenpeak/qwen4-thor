import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {resolve} from 'node:path';
import {pathToFileURL} from 'node:url';

const cfg = JSON.parse(readFileSync(0,'utf8'));
const {default:OpenAI} = await import(pathToFileURL(resolve(process.argv[2],'index.mjs')));
const {version} = JSON.parse(readFileSync(resolve(process.argv[2],'package.json')));
const writer = await import(pathToFileURL(resolve('tools/serve_responses/write_client.mjs')));
const events = [];
const client = new OpenAI({baseURL:cfg.url,apiKey:cfg.owner,maxRetries:2,timeout:6000,
  fetch:async (url,init) => {
    const u = new URL(url);
    assert.equal(u.origin,new URL(cfg.url).origin);
    assert.equal(init.redirect,'error');
    const req = new Request(url,init);
    const response = await fetch(req);
    const value = await response.clone().json();
    events.push([req.method,u.pathname+u.search,req.headers.get('idempotency-key'),
      req.headers.get('x-stainless-retry-count'),response.status,value.error?.code??value.id,
      response.headers.get('x-should-retry')]);
    if (!u.search && response.status===200) {
      await response.arrayBuffer();
      throw new Error('Drop one committed reply');
    }
    return response;
  }});
const payload = Buffer.from(cfg.hex,'hex');
const file = {filename:'answer.txt',mime_type:'text/plain',purpose:'user_data',data:payload};
for (const [create,lookup,data,extra,name] of [
  [writer.createFileOnce,writer.recoverFileWrite,file,{},'create_file_once'],
  [writer.addUploadPartOnce,writer.recoverUploadPart,payload,{uploadId:cfg.upload},'add_upload_part_once']]) {
  const key = cfg.tag+'-'+name;
  const opts = {...extra,key,capabilities:cfg.caps};
  await assert.rejects(lookup(client,data,{...opts,key:key+'-missing'}),
    e => e.status===409 && e.code==='stored_write_outcome_unknown');
  await assert.rejects(create(client,data,opts),e => e instanceof OpenAI.APIConnectionError &&
    e.cause.message==='Drop one committed reply');
  const restored = await lookup(client,data,opts);
  assert.equal(restored.id,events.at(-2)[5]);
  assert.equal(restored.id,events.at(-1)[5]);
}
console.log(JSON.stringify({version,events}));

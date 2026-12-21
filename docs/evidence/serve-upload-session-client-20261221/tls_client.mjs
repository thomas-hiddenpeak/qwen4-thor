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
    if (u.pathname.endsWith('/uploads') || u.pathname.endsWith('/complete')) {
      const spec = u.pathname.endsWith('/uploads') ? {...cfg.spec} : {part_ids:[events[7][4],events[6][4]]};
      if ([3,5,9].includes(events.length)) spec.q4t_replay_only = true;
      assert.deepEqual(await req.clone().json(),spec);
    }
    const response = await fetch(req);
    const value = await response.clone().json();
    assert.equal(response.status,200,JSON.stringify(value.error));
    const drop = [4,8].includes(events.length);
    events.push([u.pathname+u.search,req.headers.get('idempotency-key'),
      req.headers.get('x-stainless-retry-count'),response.status,value.id,value.status??null,
      value.file?.id??null,drop,req.method]);
    if (drop) {
      await response.arrayBuffer();
      throw new Error('Drop one committed reply');
    }
    return response;
  }});
const payload = Buffer.from(cfg.hex,'hex');
const create = {capabilities:cfg.caps,key:cfg.tag+'-unused'};
const spec = cfg.spec;
const a = await writer.createUploadOnce(client,spec,create);
assert.equal(a.status,'pending');
const cancelled = await writer.cancelUploadOnce(client,spec,{uploadId:a.id});
assert.equal(cancelled.status,'cancelled');
await assert.rejects(writer.createUploadOnce(client,spec,create),/no longer pending/);
assert.deepEqual(await writer.recoverUploadWrite(client,spec,{...create,uploadId:a.id}),cancelled);
const opts = {...create,key:cfg.tag+'-use'};
const lost = e => e instanceof OpenAI.APIConnectionError && e.cause.message==='Drop one committed reply';
await assert.rejects(writer.createUploadOnce(client,spec,opts),lost);
const pending = await writer.recoverUploadWrite(client,spec,{...opts,uploadId:null});
const uploadId = pending.id;
assert.equal(pending.status,'pending');
assert.notEqual(a.id,uploadId);
assert.equal(uploadId,events[4][4]);
const ids = [];
for (const [index,chunk] of [[1,payload.subarray(5)],[0,payload.subarray(0,5)]]) {
  const part = await writer.addUploadPartOnce(client,chunk,{
    key:cfg.tag+'-part-'+index,uploadId,capabilities:cfg.caps,
  });
  ids.unshift(part.id);
}
await assert.rejects(writer.completeUploadOnce(client,spec,{uploadId,completion:{part_ids:ids}}),lost);
const restored = await writer.recoverUploadWrite(client,spec,{...opts,uploadId});
assert.equal(restored.status,'completed');
assert.equal(restored.file.id,events[8][6]);
console.log(JSON.stringify({version,events}));

import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {resolve} from 'node:path';
import {pathToFileURL} from 'node:url';
import {readBatchSnapshot,singleWriteClient} from '../../../tools/serve_responses/write_client.mjs';

const pkg = process.argv[2];
const {default: OpenAI} = await import(pathToFileURL(resolve(pkg,'index.mjs')));
const {version} = JSON.parse(readFileSync(resolve(pkg,'package.json')));
const sent = [], checks = {};
let job;
const client = new OpenAI({apiKey:'fixture',baseURL:'https://q4t.invalid/v1',fetch:async (url,init)=>{
  sent.push([init.method,String(url),init.body == null ? null : JSON.parse(init.body)]);
  return Response.json(job);
}});
for (const [name,[request,reply,valid]] of Object.entries(JSON.parse(readFileSync(0,'utf8')))) {
  job = reply;
  sent.length = 0;
  const body = structuredClone(request);
  const read = () => readBatchSnapshot(client,body,{batchId:job.id});
  if (valid) {
    const result = await singleWriteClient(client).batches.create(body);
    assert.deepEqual(result.metadata,job.metadata,name);
    assert.equal(result.id,job.id);
    assert.deepEqual(await read(),{batch:job,files:[]});
  } else {
    await assert.rejects(read(),TypeError);
  }
  const url = 'https://q4t.invalid/v1/batches';
  assert.deepEqual(sent,valid ? [['POST',url,request],['GET',url+'/'+job.id,null]] : [],name);
  assert.deepEqual(body,request);
  checks[name] = sent.length;
}
console.log(JSON.stringify({version,async_:checks}));

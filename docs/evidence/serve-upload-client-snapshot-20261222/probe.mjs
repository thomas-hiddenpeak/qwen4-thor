import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {resolve} from 'node:path';
import {pathToFileURL} from 'node:url';

const pkg = process.argv[2];
const {version} = JSON.parse(readFileSync(resolve(pkg,'package.json')));
const {default:OpenAI} = await import(pathToFileURL(resolve(pkg,'index.mjs')));
const api = await import(pathToFileURL(resolve('tools/serve_responses/write_client.mjs')));
const batches = await import(pathToFileURL(resolve('tools/serve_responses/batch_results.mjs')));
const data = JSON.parse(readFileSync(0,'utf8'));
const {job,files} = data;
const {original:upload,digest:sha256,request} = data;
const node = {};
for (const name of data.cases) {
  for (const field of ['OPENAI_CUSTOM_HEADERS','OPENAI_PROJECT_ID','OPENAI_ORG_ID']) delete process.env[field];
  const trace = [],defaults = {'x-scope':'original'};
  const batch = name.startsWith('batch-'), fault = name.replace(/^batch-/,'');
  let issued = 0;
  const client = new OpenAI({apiKey:fault==='dynamic'? async () => 'issued-'+ (++issued) : 'fixture',
    project:fault.startsWith('env')?undefined:'one',organization:fault.startsWith('env')?undefined:'original',baseURL:'https://fixture.invalid/record/v1',
    defaultHeaders:defaults,maxRetries:2,fetch:async (url,opts) => {
      const u = new URL(url), h = new Headers(opts.headers);
      const number = trace.length+1,expected = fault==='dynamic' ? 'issued-'+number : 'fixture';
      trace.push([opts.method,u.hostname,u.pathname+u.search,h.get('authorization')==='Bearer '+expected,
        h.get('x-scope'),h.get('idempotency-key'),opts.body ? JSON.parse(opts.body) : null,
        h.get('openai-project'),h.get('openai-organization'),h.get('x-scope-extra')]);
      assert.equal(opts.redirect,'error');
      if (fault.startsWith('env') && number===(fault.endsWith('last')?4:1)) {
        process.env.OPENAI_CUSTOM_HEADERS='X-Scope-Extra: next';
        process.env.OPENAI_PROJECT_ID=process.env.OPENAI_ORG_ID='next';
      }
      if (number===(fault==='second'?4:1)) {
        if (['key','all','second','first'].includes(fault)) client.apiKey='other';
        if (['base','all','second','first','dynamic'].includes(fault)) client.baseURL='https://other.invalid/next/v1';
        if (['header','all','second','first'].includes(fault)) {
          defaults['x-scope']='next';
          client._options.defaultHeaders['x-scope']='next';
        }
        if (['owner','all','second','first'].includes(fault)) client.project=client.organization='next';
      }
      if (number===1) return Response.json(batch ? job : upload);
      if (batch && number<=3) return Response.json(files[number-2].file);
      assert.ok(number<=(batch?5:2));
      assert.equal(h.get('accept-encoding'),'identity');
      const raw = Buffer.from(batch?files[number-4].data:data.data,'base64');
      return new Response(raw,{headers:{'content-type':'application/octet-stream','content-length':String(raw.length)}});
    }});
  if (batch) {
    const result = await batches.readBatchResults(client,data.batch_request,{batchId:job.id,
      inputBytes:Buffer.from(data.input,'base64'),inputSha256:data.input_sha256,maxBytes:data.max_bytes,
      fileDigests:fault==='first'?'from_origin':data.digests});
    assert.deepEqual(result.rows.map(r => r.status_code),[200,502]);
    assert.deepEqual(Object.fromEntries(result.files.map(f=>[f.file.id,f.sha256])),data.digests);
  } else {
    const result = await api.verifyCompletedUpload(client,request,{key:'receipt',uploadId:upload.id,
      fileId:upload.file.id,sha256,capabilities:data.caps});
    assert.deepEqual(result,{upload,content:{bytes:upload.bytes,file_id:upload.file.id,sha256}});
  }
  if (fault==='dynamic') assert.equal(issued,trace.length);
  node[name]=['ok',trace];
}
console.log(JSON.stringify({version,node}));

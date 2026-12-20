import assert from 'node:assert/strict';
import {createHash} from 'node:crypto';
import {readFileSync} from 'node:fs';
import {resolve} from 'node:path';
import {pathToFileURL} from 'node:url';

const [source,mode,pkg] = process.argv.slice(2);
const {default:OpenAI} = await import(pathToFileURL(resolve(pkg,'index.mjs')));
const {version} = JSON.parse(readFileSync(resolve(pkg,'package.json')));
const writer = await import(pathToFileURL(resolve(source,'write_client.mjs')));
const {rows} = JSON.parse(readFileSync(0,'utf8'));
const node = {};
for (const preset of [false,true]) {
  let sent,row;
  const client = new OpenAI({apiKey:'fixture',baseURL:'https://fixture.invalid/receipt/v1',maxRetries:2,
    defaultHeaders:preset?{'idempotency-key':'global'}:{},
    fetch:async (url,init) => {
      const u = new URL(url);
      assert.equal(u.origin,'https://fixture.invalid');
      assert.equal(init.redirect,'error');
      const req = new Request(url,init), fields = [];
      const form = await req.formData();
      for (const [name,value] of form) {
        if (typeof value==='string') fields.push([name,value]);
        else {
          const bytes = Buffer.from(await value.arrayBuffer());
          const info = [bytes.length,createHash('sha256').update(bytes).digest('hex')];
          if (name==='file') info.push(value.name,value.type);
          fields.push([name,info]);
        }
      }
      const values = name => req.headers.has(name)?[req.headers.get(name)]:[];
      sent.push([init.method,u.pathname+u.search,values('idempotency-key'),
        values('x-stainless-retry-count'),fields.sort((a,b)=>a[0].localeCompare(b[0]))]);
      if (!row.status) throw new Error('lost');
      return new Response(row.wire,{status:row.status,headers:{'Content-Type':row.media,Location:'/v1/files'}});
    }});
  for (row of rows) {
    if (row.preset!==preset) continue;
    sent = [];
    const {kind,source,key,known,lookup,upload} = row;
    const data = Buffer.from(row.hex,'hex');
    let result;
    try {
      if (mode==='baseline') {
        const view = writer.singleWriteClient(client);
        const opts = {headers:{'Idempotency-Key':key},query:lookup?{q4t_replay_only:'true'}:{}};
        if (kind==='file') {
          const file = new File([data],source.filename,{type:source.mime_type});
          const extra = source.expires_after ? {expires_after:source.expires_after} : {};
          await view.files.create({file,purpose:source.purpose,...extra},opts);
        } else await view.uploads.parts.create(upload,{data:new File([data],'blob')},opts);
      } else {
        const opts = {key,capabilities:row.caps};
        const actual = kind==='file' ?
          (lookup ? await writer.recoverFileWrite(client,{...source,data},{...opts,fileId:known}) :
            await writer.createFileOnce(client,{...source,data},opts)) :
          (lookup ? await writer.recoverUploadPart(client,data,{...opts,uploadId:upload,partId:known}) :
            await writer.addUploadPartOnce(client,data,{...opts,uploadId:upload}));
        assert.deepEqual(actual,JSON.parse(row.wire));
      }
      result = 'returned';
    } catch (err) {
      if (err instanceof OpenAI.APIConnectionError) {
        assert.equal(err.cause.message,'lost');
        result = 'lost';
      } else if (err instanceof OpenAI.APIError) result = String(err.status);
      else if (err instanceof TypeError) result = sent.length?'rejected':'stopped';
      else throw err;
    }
    assert.equal(client.maxRetries,2);
    node[row.name] = [result,sent];
  }
}
console.log(JSON.stringify({version,node}));

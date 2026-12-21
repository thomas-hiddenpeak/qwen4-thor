import assert from 'node:assert/strict';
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
      const req = new Request(url,init);
      assert.match(req.headers.get('content-type'),/^application\/json/);
      const values = name => req.headers.has(name)?[req.headers.get(name)]:[];
      sent.push([init.method,u.pathname+u.search,values('idempotency-key'),
        values('x-stainless-retry-count'),await req.json()]);
      if (!row.status) throw new Error('lost');
      return new Response(row.wire,{status:row.status,headers:{'Content-Type':row.media,Location:'/v1/uploads'}});
    }});
  for (row of rows) {
    if (row.preset!==preset) continue;
    sent = [];
    const {source,key,known,lookup,caps} = row;
    let result;
    try {
      if (mode==='baseline' && !lookup) {
        await writer.singleWriteClient(client).uploads.create(source,{headers:{'Idempotency-Key':key}});
      } else {
        const opts = {key,capabilities:caps};
        const actual = lookup ? await writer.recoverUploadWrite(client,source,{...opts,uploadId:known}) :
          await writer.createUploadOnce(client,source,opts);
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

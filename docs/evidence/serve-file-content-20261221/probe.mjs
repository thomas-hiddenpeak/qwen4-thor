import assert from 'node:assert/strict';
import {createHash} from 'node:crypto';
import {readFileSync} from 'node:fs';
import {resolve} from 'node:path';
import {pathToFileURL} from 'node:url';

const [source,mode,pkg] = process.argv.slice(2);
const {default:OpenAI} = await import(pathToFileURL(resolve(pkg,'index.mjs')));
const {version} = JSON.parse(readFileSync(resolve(pkg,'package.json')));
const writer = await import(pathToFileURL(resolve(source,'write_client.mjs')));
const rows = JSON.parse(readFileSync(0,'utf8'));
const baseline = mode==='baseline';
const node = {};
let row,sent,closed;
const digest = bytes => createHash('sha256').update(bytes).digest('hex');
const client = new OpenAI({baseURL:'https://fixture.invalid/receipt/v1',apiKey:'fixture',
  maxRetries:baseline?0:2,fetch:async (url,init) => {
    const u = new URL(url);
    assert.equal(u.origin,'https://fixture.invalid');
    assert.equal(init.redirect,'error');
    const headers = new Headers(init.headers);
    sent.push([init.method.toUpperCase(),u.pathname+u.search,headers.get('x-stainless-retry-count'),
      headers.get('accept-encoding')]);
    if (row.status>=300) return Response.json({error:{message:'fixture'}},{status:row.status,
      headers:{Location:'/other','X-Should-Retry':'true'}});
    const blocks = [...row.chunks];
    const stream = new ReadableStream({
      pull(c) {
        if (blocks.length) return c.enqueue(Buffer.from(blocks.shift(),'hex'));
        closed++;
        if (row.interrupt) c.error(new Error('late disconnect'));
        else c.close();
      },
      cancel() { closed++; },
    },{highWaterMark:0});
    return new Response(stream,{status:row.status,headers:row.headers});
  }});
for (row of rows) {
  sent = [];
  closed = 0;
  let outcome;
  try {
    if (baseline) {
      const wire = await client.files.content(row.file,{headers:{'Accept-Encoding':'identity'},
        fetchOptions:{redirect:'error'}}).asResponse();
      outcome = digest(new Uint8Array(await wire.arrayBuffer()));
    } else {
      const opts = {expectedBytes:row.size,sha256:row.digest};
      if (row.read) {
        const bytes = await writer.readVerifiedFile(client,row.file,{...opts,maxBytes:row.limit});
        assert.ok(bytes instanceof Uint8Array && bytes.byteLength===row.size);
        outcome = digest(bytes);
      } else {
        const receipt = await writer.verifyFileContent(client,row.file,opts);
        assert.deepEqual(receipt,{file_id:row.file,bytes:row.size,sha256:row.digest});
        outcome = receipt.sha256;
      }
    }
  } catch(e) {
    if (e instanceof OpenAI.APIError) outcome = String(e.status);
    else if (e.message==='late disconnect') outcome = 'lost';
    else if (e instanceof TypeError) outcome = sent.length?'rejected':'stopped';
    else throw e;
  }
  node[row.name] = [outcome,sent,closed];
}
console.log(JSON.stringify({version,node}));

import assert from 'node:assert/strict';
import {createHash} from 'node:crypto';
import {readFileSync} from 'node:fs';
import {resolve} from 'node:path';
import {pathToFileURL} from 'node:url';

const cfg = JSON.parse(readFileSync(0,'utf8'));
const {default:OpenAI} = await import(pathToFileURL(resolve(process.argv[2],'index.mjs')));
const {version} = JSON.parse(readFileSync(resolve(process.argv[2],'package.json')));
const writer = await import(pathToFileURL(resolve('tools/serve_responses/write_client.mjs')));
const events = [], results = [];
for (const other of [false,true]) {
  const client = new OpenAI({baseURL:cfg.url,apiKey:other?cfg.other:cfg.owner,maxRetries:2,timeout:6000,
    fetch:async (url,init) => {
      const u = new URL(url);
      assert.equal(u.origin,new URL(cfg.url).origin);
      assert.equal(init.redirect,'error');
      const req = new Request(url,init);
      const response = await fetch(req);
      events.push([req.method,u.pathname+u.search,req.headers.get('accept-encoding'),
        req.headers.get('x-stainless-retry-count'),response.status]);
      return response;
    }});
  for (const name of (other?['other']:['record','binary','empty','wrong'])) {
    const entry = cfg.files[['wrong','other'].includes(name)?'record':name];
    const options = {expectedBytes:entry.bytes,sha256:entry.sha256};
    if (name==='binary') {
      const checked = await writer.verifyFileContent(client,entry.file_id,options);
      assert.deepEqual(checked,entry);
      results.push([name,checked.sha256]);
      continue;
    }
    const call = writer.readVerifiedFile(client,entry.file_id,{...options,maxBytes:entry.bytes,
      sha256:name==='wrong'?'0'.repeat(64):entry.sha256});
    if (name==='wrong') {
      await assert.rejects(call,/SHA-256 mismatch/);
      results.push([name,'rejected']);
    } else if (other) {
      await assert.rejects(call,e => {
        results.push([name,e.code]);
        return e.status===404;
      });
    } else {
      const bytes = await call;
      assert.equal(bytes.byteLength,entry.bytes);
      const sha = createHash('sha256').update(bytes).digest('hex');
      assert.equal(sha,entry.sha256);
      results.push([name,sha]);
    }
  }
}
console.log(JSON.stringify({version,events,results}));

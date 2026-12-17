import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {resolve} from 'node:path';
import {pathToFileURL} from 'node:url';

const data = JSON.parse(readFileSync(0,'utf8'));
const dir = process.argv[2];
const {default: OpenAI} = await import(pathToFileURL(resolve(dir,'index.mjs')));
const {version} = JSON.parse(readFileSync(resolve(dir,'package.json')));
assert.equal(data.sdk, 'node-'+version);
const records = await Promise.all(data.rows.map(async row => {
  const attempts = [];
  const client = new OpenAI({
    apiKey:'fixture',baseURL:'https://q4t.invalid/v1',maxRetries:2,
    fetch:async (url,opts) => {
      assert.equal(String(url),'https://q4t.invalid'+row.uri);
      assert.equal(opts.method,row.method);
      assert.equal(opts.body || '',row.body);
      const h = new Headers(opts.headers);
      assert.equal(h.get('openai-beta'),row.beta);
      const count = h.get('x-stainless-retry-count');
      assert.equal(count,String(attempts.length));
      assert.ok(attempts.length<2);
      attempts.push(count);
      if (attempts.length===1) throw new Error('lost initial write');
      return new Response(row.wire,{status:row.status,
        headers:{'content-type':'application/json','x-should-retry':row.stop}});
    }
  });
  const headers = row.beta ? {'OpenAI-Beta':row.beta} : {};
  const path = row.uri.slice(3);
  const submit = () => row.method==='POST' ?
    client.post(path,{headers,body:JSON.parse(row.body)}) : client.delete(path,{headers});
  await assert.rejects(submit(),e=>e.status===409 && e.code==='stored_write_outcome_unknown');
  assert.deepEqual(attempts,['0','1']);
  return [row.method,row.uri,attempts,row.status,'stored_write_outcome_unknown'];
}));
console.log(JSON.stringify({version,reports:{async:records}}));

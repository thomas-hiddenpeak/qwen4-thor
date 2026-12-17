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
    apiKey:'fixture', baseURL:'https://q4t.invalid/v1', maxRetries:2,
    fetch:async (url,opts) => {
      const request = new Request(url, {...opts, duplex:'half'});
      const headers = request.headers;
      const body = Buffer.from(await request.clone().arrayBuffer()).toString('base64');
      const list = name => headers.has(name) ? [headers.get(name)] : [];
      attempts.push({method:opts.method,url:String(url),body,media:list('content-type'),
        beta:list('openai-beta'),count:list('x-stainless-retry-count')});
      if (attempts.length === 1) throw new Error('lost first reply');
      return new Response(row.wire,{status:row.status,
        headers:{'content-type':'application/json','x-should-retry':row.stop}});
    }
  });
  const [name,id,parents,body] = row.call;
  const resource = name.replace(/_([a-z])/g,(_,c)=>c.toUpperCase());
  const parts = resource.split('.');
  const action = parts.pop();
  const target = parts.reduce((parent,k)=>parent[k],client);
  const entry = {index:row.index,resource,attempts};
  try {
    for (const [field,value] of Object.entries(body)) {
      if (value?.fixture_file) {
        const [filename,type] = value.fixture_file;
        body[field] = new File(['q4t fixture'],filename,{type});
      }
    }
    await target[action](...(id ? [id] : []),{...parents,...body});
    entry.failure = 'successful retry';
  } catch (e) {
    if (e.status) Object.assign(entry,{status:e.status,code:e.code});
    else entry.failure = String(e);
  }
  return entry;
}));
console.log(JSON.stringify({version,reports:{async:records}}));

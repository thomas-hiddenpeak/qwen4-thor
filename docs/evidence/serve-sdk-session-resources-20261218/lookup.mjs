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
    apiKey:'fixture', baseURL:'https://q4t.invalid/v1', maxRetries:0,
    fetch:async (url,opts) => {
      const headers = new Headers(opts.headers);
      const list = k => headers.has(k) ? [headers.get(k)] : [];
      attempts.push({method:opts.method,url:String(url),body:JSON.parse(opts.body),
        key:list('idempotency-key'),count:list('x-stainless-retry-count'),
        beta:list('openai-beta'),media:list('content-type')});
      const extra = row.status===409 ? {'x-should-retry':'false'} : {};
      return new Response(row.reply,{status:row.status,
        headers:{'content-type':'application/json',...extra}});
    }
  });
  const parts = row.resource.split('.');
  const action = parts.pop();
  const target = parts.reduce((parent,k)=>parent[k],client);
  const result = {case:row.case,resource:row.resource,attempts};
  assert.equal(row.body.q4t_replay_only,true);
  try {
    const reply = await target[action](...row.args,row.body,{headers:{'Idempotency-Key':row.key}});
    result.identity = Object.fromEntries(row.fields.map(key=>[key,reply[key]]));
    if (row.fields.includes('first_id')) result.items = reply.data.map(item=>item.id);
  } catch (err) {
    if (!err.status) throw err;
    Object.assign(result,{status:err.status,code:err.code});
  }
  return result;
}));
console.log(JSON.stringify({version,reports:{async:records}}));

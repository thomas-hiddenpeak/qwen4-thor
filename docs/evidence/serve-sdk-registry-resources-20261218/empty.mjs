import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {resolve} from 'node:path';
import {pathToFileURL} from 'node:url';

const data = JSON.parse(readFileSync(0,'utf8'));
const {default: OpenAI} = await import(pathToFileURL(resolve(process.argv[2],'index.mjs')));
const {version} = JSON.parse(readFileSync(resolve(process.argv[2],'package.json')));
assert.equal(data.sdk,'node-'+version);
assert.ok(Number.isInteger(data.port));
const baseURL = 'http://127.0.0.1:'+data.port+'/v1';
const client = new OpenAI({apiKey:'A'.repeat(40),baseURL,maxRetries:2,timeout:4000,
  fetch:(url,opts)=>fetch(url,{...opts,redirect:'error'})});
const auto = client.beta.agents.automations;
const results = [];
for (const submit of [()=>auto.pause('automation_a'),()=>auto.resume('automation_a'),
                      ()=>auto.invocations.create('automation_a',{})]) {
  await assert.rejects(submit(),e=>{
    results.push([e.status,e.code,[e.headers?.get('x-should-retry')]]);
    return true;
  });
}
console.log(JSON.stringify({async:results}));

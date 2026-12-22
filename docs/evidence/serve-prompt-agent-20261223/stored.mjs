import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { pathToFileURL } from 'node:url';

const [root,pkg,port] = process.argv.slice(2);
const {default: OpenAI} = await import(pathToFileURL(resolve(pkg,'index.mjs')));
const {version: sdk} = JSON.parse(readFileSync(resolve(pkg,'package.json')));
const api = await import(pathToFileURL(resolve(root,'tools/serve_responses/stream_client.mjs')));
const {rid,request,version,expected,mock} = JSON.parse(readFileSync(0,'utf8'));
const sent = [], baseURL = 'http://127.0.0.1:' + port + '/v1';
const client = new OpenAI({apiKey:'local',baseURL,maxRetries:0,timeout:8000,fetch:async (url, options) => {
  assert.equal(sent.length,0);
  assert.equal(url,baseURL + '/responses/' + rid + '?beta=true');
  assert.equal(options.method,'GET');
  assert.equal(options.redirect,'error');
  assert.equal(new Headers(options.headers).get('openai-beta'),'responses_multi_agent=v1');
  sent.push(options.method);
  return Number(port) ? fetch(url,options) : Response.json(mock);
}});
const retrieve = multiAgent => api.retrieveStoredResponse(client,request,{
  responseId:rid,promptVersion:version,beta:true,multiAgent
});
await assert.rejects(retrieve(false),api.ResponseStreamProtocolError);
assert.equal(sent.length,0);
const reply = await retrieve(true);
assert.deepEqual(sent,['GET']);
assert.equal(reply.id,rid);
assert.equal(reply.prompt.version,version.version);
const answer = reply.output.filter(x => x.type==='message').flatMap(x => x.content)
  .filter(x => x.type==='output_text').map(x => x.text).join('').trim();
assert.equal(answer,expected);
console.log(JSON.stringify({sdk:'node-'+sdk,sent,rid,answer,version:version.version}));

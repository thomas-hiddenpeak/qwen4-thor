import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {resolve} from 'node:path';
import {pathToFileURL} from 'node:url';

const [root,pkg] = process.argv.slice(2);
const reader = await import(pathToFileURL(resolve(root,'tools/serve_responses/stream_client.mjs')));
const {default: OpenAI} = await import(pathToFileURL(resolve(pkg,'index.mjs')));
const {version} = JSON.parse(readFileSync(resolve(pkg,'package.json')));
const results = {};
for (const [name,row] of Object.entries(JSON.parse(readFileSync(0,'utf8')))) {
  const {id,beta,body,history,approvals} = row;
  const original = structuredClone(row), calls = [], observations = [];
  let post = true;
  const sdk = new OpenAI({baseURL:'https://q4t.invalid/v1',apiKey:'fixture',maxRetries:2,
    fetch:async (url,init) => {
      calls.push(init.method);
      const u = new URL(url);
      assert.equal(u.origin,'https://q4t.invalid');
      assert.equal(new Headers(init.headers).get('x-stainless-retry-count'),'0');
      assert.equal(init.redirect,'error');
      assert.deepEqual([...u.searchParams],beta ? [['beta','true']] : []);
      assert.ok(!init.body);
      assert.equal(init.method,post?'POST':'GET');
      assert.equal(u.pathname,'/v1/responses/'+id+(post?'/cancel':''));
      if (post && row.lost) throw new TypeError('simulated receipt loss');
      return Response.json(post ? row.post : row.stored);
    }});
  const params = {beta,responseId:id,toolHistory:history,mcpApprovalRequests:approvals};
  for (post of [true,false]) {
    try {
      const method = post ? reader.cancelBackgroundResponse : reader.retrieveStoredResponse;
      const result = await method(sdk,body,params);
      assert.equal(result.id,id);
      assert.equal(result.status,row.stored.status);
      observations.push(result.status);
      break;
    } catch (error) {
      if (error instanceof reader.ResponseStreamProtocolError) {
        assert.equal(error.response_id,id,name);
        observations.push(error.message);
      } else {
        assert.ok(post && row.lost && error instanceof OpenAI.APIConnectionError,name+' '+error);
        observations.push('lost');
      }
    }
    if (calls.length!==1 || calls[0]!=='POST') break;
  }
  assert.deepEqual(row,original);
  results[name]=[calls,observations];
}
console.log(JSON.stringify({tag:'node-'+version,node:results}));

import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {resolve} from 'node:path';
import {pathToFileURL} from 'node:url';
const [source,pkg] = process.argv.slice(2);
const {default:OpenAI} = await import(pathToFileURL(resolve(pkg,'index.mjs')));
const {version} = JSON.parse(readFileSync(resolve(pkg,'package.json')));
const reader = await import(pathToFileURL(resolve(source,'stream_client.mjs')));
const writer = await import(pathToFileURL(resolve(source,'write_client.mjs')));
const evaluations = await import(pathToFileURL(resolve(source,'eval_client.mjs')));
const capabilities = JSON.parse(readFileSync(0,'utf8'));
const results = {};
for (const mode of ['clean','pre','late']) {
  for (const action of ['anonymous','keyed','recover','recover-beta','cancel','cancel-beta','eval','stored']) {
    const sent = results[mode+'/'+action] = [];
    const injected = {'Idempotency-Key':'global','X-Stainless-Retry-Count':'7'};
    const shared = mode==='pre' ? {headers:injected} : {};
    const client = new OpenAI({apiKey:'fixture',baseURL:'https://fixture.invalid/v1',fetchOptions:shared,
      fetch:async (url,init) => {
        const headers = new Headers(init.headers);
        assert.equal(init.redirect,'error');
        sent.push([headers.get('idempotency-key'),headers.get('x-stainless-retry-count')]);
        return Response.json({error:{message:'fixture'}},{status:404});
      }});
    const lookup = {key:'chosen',capabilities};
    const beta = action.endsWith('-beta');
    try {
      let p;
      if (action.startsWith('recover')) p=reader.recoverStoredResponse(client,{input:'Q'},{...lookup,beta});
      else if (action.startsWith('cancel')) p=reader.cancelBackgroundResponse(client,
        {input:'Q',background:true},{responseId:'resp_a',beta});
      else if (action==='stored') p=reader.recoverStoredWrite(client,'/v1/conversations',{},lookup);
      else if (action==='eval') p=evaluations.recoverEvalWrite(client,'/v1/evals',{},lookup);
      else p=writer.singleWriteClient(client).post('/responses',{body:{input:'Q'},
        headers:action==='keyed'?{'Idempotency-Key':'chosen'}:{}});
      if (mode==='late') queueMicrotask(()=>{shared.headers=injected;});
      await p;
      assert.fail('Expected rejection');
    } catch (e) {
      if (sent.length) assert.equal(e.status,404);
      else assert.match(e.message,/SDK (fetch )?override/);
    }
    assert.equal(client.fetchOptions,shared);
    if (mode==='late') assert.equal(shared.headers,injected);
  }
}
console.log(JSON.stringify({version,results}));

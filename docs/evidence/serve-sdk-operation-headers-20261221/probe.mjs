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
const {rows,capabilities} = JSON.parse(readFileSync(0,'utf8'));
const node = {};

for (const mode of ['clean','sdk-key','sdk-count','headers-key','array-count']) {
  const defaults = {'X-Project':'original'};
  if (mode.endsWith('-key')) defaults['idempotency-key'] = 'global';
  if (mode.endsWith('-count')) defaults['X-Stainless-Retry-Count'] = '7';
  const defaultHeaders = mode.startsWith('headers-') ? new Headers(defaults) :
    mode.startsWith('array-') ? Object.entries(defaults) : defaults;
  let sent, row;
  const client = new OpenAI({
    apiKey:'fixture',baseURL:'https://fixture.invalid/gateway/v1',maxRetries:2,defaultHeaders,
    fetch:async (url,init) => {
      const u = new URL(url);
      assert.equal(u.origin,'https://fixture.invalid');
      const h = new Headers(init.headers);
      assert.equal(h.get('x-project'),'original');
      assert.equal(init.redirect,'error');
      const values = key=>h.has(key)?[h.get(key)]:[];
      sent.push([init.method,u.pathname+u.search,values('idempotency-key'),values('x-stainless-retry-count'),
        JSON.parse(init.body||'{}').q4t_replay_only??null]);
      if (row.lost) throw new Error('dropped');
      return Response.json({error:{message:'fixture'}},{status:404});
    }
  });
  for (row of rows) {
    sent = [];
    const {action,body,target,beta} = row;
    const lookup = {key:'chosen',capabilities};
    try {
      if (row.write) {
        const view = writer.singleWriteClient(client);
        if (action==='delete') await view.delete(target);
        else await view.post(target,{body,headers:row.keyed?{'Idempotency-Key':'chosen'}:{}});
      } else if (action.startsWith('recover')) await reader.recoverStoredResponse(client,body,{...lookup,beta});
      else if (action.startsWith('cancel')) await reader.cancelBackgroundResponse(client,body,{responseId:'resp_a',beta});
      else if (action==='stored'||action==='update') await reader.recoverStoredWrite(client,'/v1'+target,body,lookup);
      else if (action==='batch') await writer.recoverBatchWrite(client,body,lookup);
      else if (action==='upload') await writer.recoverUploadWrite(client,body,{...lookup,uploadId:null});
      else {
        assert.equal(action,'eval');
        await evaluations.recoverEvalWrite(client,'/v1/evals',body,lookup);
      }
      assert.fail('Expected a controlled error');
    } catch (e) {
      if (e instanceof OpenAI.NotFoundError) assert.ok(!row.lost&&sent.length===1);
      else if (e instanceof OpenAI.APIConnectionError) assert.ok(row.lost&&sent.length===1&&e.cause.message==='dropped');
      else {
        assert.match(e.message,/operation header/);
        assert.equal(sent.length,0);
      }
    }
    assert.equal(client.maxRetries,2);
    assert.deepEqual([...new Headers(client._options.defaultHeaders)], [...new Headers(defaults)]);
    node[mode+'/'+row.name] = sent;
  }
}
console.log(JSON.stringify({version,node}));

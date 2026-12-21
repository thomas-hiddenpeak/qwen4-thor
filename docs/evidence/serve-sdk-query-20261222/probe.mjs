import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {resolve} from 'node:path';
import {pathToFileURL} from 'node:url';

const [source,pkg] = process.argv.slice(2);
const {default:OpenAI} = await import(pathToFileURL(resolve(pkg,'index.mjs')));
const {version} = JSON.parse(readFileSync(resolve(pkg,'package.json')));
const reader = await import(pathToFileURL(resolve(source,'stream_client.mjs')));
const helper = name => import(pathToFileURL(resolve(source,name+'_client.mjs')));
const writer = await helper('write'), files = await helper('files');
const evaluations = await import(pathToFileURL(resolve(source,'eval_client.mjs')));
const {rows,include,capabilities} = JSON.parse(readFileSync(0,'utf8'));
const node = {};
for (const [action,beta,multiAgent] of rows) {
  const label = action+(beta?'/beta':'/ordinary')+(multiAgent?'/multi':'/plain');
  const extra = beta ? {'include[]':'reasoning.encrypted_content'} : {beta:'true'};
  for (const mode of ['clean','lost','pre','late']) {
    const defaults = mode==='pre' ? {...extra} : {};
    const sent = [];
    const client = new OpenAI({
      apiKey:'fixture',baseURL:'https://fixture.invalid/gateway/v1',maxRetries:2,defaultQuery:defaults,
      fetch:async (url,init) => {
        const u = new URL(url);
        assert.equal(u.origin,'https://fixture.invalid');
        const h = new Headers(init.headers);
        assert.equal(init.redirect,'error');
        const values = k => h.has(k)?[h.get(k)]:[];
        sent.push([init.method,u.pathname+u.search,values('openai-beta'),values('idempotency-key'),
          values('x-stainless-retry-count'),JSON.parse(init.body||'{}').q4t_replay_only??null]);
        if (mode==='lost') throw new Error('dropped');
        return Response.json({error:{message:'fixture'}},{status:404});
      }
    });
    const lookup = {key:'chosen',capabilities};
    const selectors = {beta,multiAgent};
    const body = {input:'Q',store:true}, responseId = 'resp_a';
    const target = '/v1/responses/'+responseId+(beta?'?beta=true':'');
    const cursor = new reader.ResponseStreamCursor(responseId,0);
    let call, status;
    try {
      switch (action) {
        case 'delete': call = writer.deleteResponseOnce(client,target,{multiAgent}); break;
        case 'get': call = reader.retrieveStoredResponse(client,body,
          {...selectors,responseId,retrievalInclude:include}); break;
        case 'recover': call = reader.recoverStoredResponse(client,body,{...selectors,...lookup}); break;
        case 'cancel': call = reader.cancelBackgroundResponse(client,{...body,background:true},
          {...selectors,responseId}); break;
        case 'resume': call = reader.resumeStoredResponse(client,{...body,stream:true},{...selectors,cursor}); break;
        case 'eval': call = evaluations.recoverEvalWrite(client,'/v1/evals',{},lookup); break;
        case 'stored': call = reader.recoverStoredWrite(client,'/v1/conversations',{},lookup); break;
        case 'files': call = files.iterFilePages(client,{limit:4,after:'file_a'}).next(); break;
        default: assert.fail(action);
      }
      if (mode==='late') Object.assign(defaults,extra);
      await call;
      assert.fail('Expected a controlled error');
    } catch (err) {
      if (err instanceof OpenAI.NotFoundError) {
        assert.ok(sent.length===1&&mode!=='lost');
        status = '404';
      } else if (err instanceof OpenAI.APIConnectionError) {
        assert.ok(mode==='lost'&&sent.length===1&&err.cause.message==='dropped');
        status = 'lost';
      } else {
        assert.match(err.message,/query|override/i,label+'/'+mode);
        assert.equal(sent.length,0);
        status = 'blocked';
      }
    }
    assert.equal(cursor.sequence_number,0);
    assert.equal(client.maxRetries,2);
    assert.deepEqual(client._options.defaultQuery,['pre','late'].includes(mode)?extra:{});
    node[label+'/'+mode] = [status,sent];
  }
}
console.log(JSON.stringify({version,node}));

import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {resolve} from 'node:path';
import {pathToFileURL} from 'node:url';
const [root,variant,pkg] = process.argv.slice(2);
const {default:OpenAI} = await import(pathToFileURL(resolve(pkg,'index.mjs')));
const {version} = JSON.parse(readFileSync(resolve(pkg,'package.json')));
const reader = await import(pathToFileURL(resolve(root,'tools/serve_responses/stream_client.mjs')));
const {singleWriteClient} = await import(pathToFileURL(resolve(root,'tools/serve_responses/write_client.mjs')));
const {rows,capabilities} = JSON.parse(readFileSync(0,'utf8'));
let row;
const sent = [], results = [];
const dispatcher = {dispatch(opts,hooks) {
  assert.equal(String(opts.origin),'https://q4t.invalid');
  assert.equal(sent.length,1);
  assert.equal(opts.path,sent[0][1]);
  hooks.onConnect(()=>{});
  if (row.status==='lost') {
    hooks.onError(new Error('lost'));
    return true;
  }
  const mime = ['stream','resume'].includes(row.action) && row.status===200?'text/event-stream':'application/json';
  const headers = ['content-type',mime,'location','/v1/responses/resp_other','x-should-retry','true'];
  hooks.onHeaders(row.status,headers.map(x=>Buffer.from(x)),()=>{},'');
  hooks.onData(Buffer.from(row.raw));
  hooks.onComplete([]);
  return true;
}};
const client = new OpenAI({apiKey:'fixture', maxRetries:2,baseURL:'https://q4t.invalid/gateway/v1',
  fetchOptions:{dispatcher,redirect:'follow'},fetch:(url,opts)=>{
    const u = new URL(url), h = new Headers(opts.headers);
    assert.equal(u.origin,'https://q4t.invalid');
    assert.equal(u.hash,'');
    assert.equal(opts.dispatcher,dispatcher);
    sent.push([opts.method,u.pathname+u.search,h.get('x-stainless-retry-count'),
      h.get('openai-beta'),h.get('idempotency-key'),opts.body?JSON.parse(opts.body):null]);
    return fetch(url,opts);
  }});
const named = !!client.beta.responses;
for (row of rows) {
  sent.length=0;
  let outcome, api = named || !row.beta ? 'resource':'resource_query';
  const {action,body,id} = row;
  if (variant==='before' && action==='resume') continue;
  const cursor = action==='resume'?new reader.ResponseStreamCursor(id,row.position):null;
  try {
    if (['create','direct-cancel','compact','count','delete'].includes(action)) {
      const once = singleWriteClient(client);
      const headers = action==='create'?{'Idempotency-Key':'original'}:{};
      if (named) {
        const service = once.beta.responses;
        await ({create:()=>service.create(body,{headers}),compact:()=>service.compact(body),
          count:()=>service.inputTokens.count(body),delete:()=>service.delete(id),
          'direct-cancel':()=>service.cancel(id)})[action]();
      } else {
        const suffix = {create:'',compact:'/compact',count:'/input_tokens',delete:'/'+id,
          'direct-cancel':'/'+id+'/cancel'}[action];
        const path = '/responses'+suffix+'?beta=true';
        api = action==='delete'?'sdk_delete':'sdk_post';
        if (action==='delete') await once.delete(path);
        else await once.post(path,{body:action==='direct-cancel'?undefined:body,headers});
      }
      assert.fail('Expected a write failure');
    } else if (['items','next'].includes(action)) {
      const query = {order:'asc',limit:1,...(row.after?{after:row.after}:{})};
      const opts = {maxRetries:0,fetchOptions:{redirect:'error'}};
      if (!named) api='sdk_get';
      const result = named ? await client.beta.responses.inputItems.list(id,query,opts) :
        await client.get('/responses/'+id+'/input_items?beta=true',{query,...opts});
      assert.equal((named?result.body:result).first_id,JSON.parse(row.raw).first_id);
      outcome='page';
    } else {
      const opts = {multiAgent:row.multi,...(row.beta?{beta:true}:{})};
      const result = await (cursor
        ? reader.resumeStoredResponse(client,body,{...opts,cursor,retrievalInclude:
            row.name==='resume-project'?['file_search_call.results','web_search_call.results']:[]})
        : ['recover','stream'].includes(action)
        ? reader.recoverStoredResponse(client,body,{...opts,key:'original',capabilities})
        : action==='cancel'? reader.cancelBackgroundResponse(client,body,{...opts,responseId:id})
        : reader.retrieveStoredResponse(client,body,{...opts,responseId:id,retrievalInclude:
            action==='project'?['file_search_call.results','web_search_call.results']:[]}));
      assert.equal(result.id,id);
      assert.equal(result.output[0].content[0].text.trim(),'42');
      if (cursor) {
        assert.ok(!['resume-gap','resume-truncated','resume-foreign'].includes(row.name));
        assert.ok(cursor.terminal && cursor.sequence_number===9);
      }
      outcome=result.status;
    }
  } catch (e) {
    if (e instanceof reader.ResponseStreamProtocolError) {
      assert.ok(cursor && ['resume-gap','resume-truncated','resume-foreign'].includes(row.name),String(e));
      outcome='rejected';
    } else if (e instanceof OpenAI.APIConnectionError) {
      assert.ok([307,'lost'].includes(row.status),String(e));
      outcome=row.status===307?'redirect_error':'disconnect';
    } else if (e instanceof OpenAI.APIError) {
      assert.equal(e.status,row.status);
      outcome=String(e.status)+([409,404].includes(e.status)?'/'+e.error.code:'');
    } else if (variant==='before' && !sent.length && /relative SDK/.test(e.message)) {
      outcome='blocked';
    } else throw e;
  }
  if (cursor && outcome!=='completed') {
    assert.equal(cursor.terminal,false);
    assert.equal(cursor.sequence_number,row.position);
  }
  assert.equal(client.maxRetries,2);
  assert.equal(client.fetchOptions.redirect,'follow');
  results.push([row.name,api,outcome,[...sent]]);
}
console.log(JSON.stringify({version,async_:results}));

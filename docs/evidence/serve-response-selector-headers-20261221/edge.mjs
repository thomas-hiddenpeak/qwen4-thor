import assert from 'node:assert/strict';
import {resolve} from 'node:path';
import {pathToFileURL} from 'node:url';

const [source,pkg] = process.argv.slice(2);
const {default:OpenAI} = await import(pathToFileURL(resolve(pkg,'index.mjs')));
const reader = await import(pathToFileURL(resolve(source,'stream_client.mjs')));
const writer = await import(pathToFileURL(resolve(source,'write_client.mjs')));
const records = {};
const value = 'responses_multi_agent=v1';
for (const mode of ['dot','prefix','map','late','microtask']) {
  const generic = mode==='dot'||mode==='prefix';
  for (const action of generic ? ['create','cancel','delete'] : ['cancel','items','retrieve','delete']) {
    const sent = [];
    const suffix = '/responses'+({create:'',cancel:'/resp_a/cancel',delete:'/resp_a',
      retrieve:'/resp_a',items:'/resp_a/input_items'})[action];
    const method = action==='delete'?'DELETE':['items','retrieve'].includes(action)?'GET':'POST';
    const headers = mode==='map'?Object.assign(new Map(),{'OpenAI-Beta':value}):new Headers();
    if (generic) headers.set('OpenAI-Beta',value);
    const client = new OpenAI({apiKey:'fixture',baseURL:'https://fixture.invalid'+(mode==='prefix'?'':'/v1'),
      defaultHeaders:headers,fetch:async (url,opts)=>{
        const u = new URL(url);
        assert.equal(u.origin,'https://fixture.invalid');
        assert.equal(u.pathname,'/v1'+suffix);
        assert.equal(opts.method,method);
        const h = new Headers(opts.headers);
        sent.push(h.has('openai-beta') ? [h.get('openai-beta')] : []);
        return Response.json({error:{message:'fixture'}},{status:404});
      }});
    const body = {input:'Q',background:true};
    const params = {responseId:'resp_a',beta:true,multiAgent:false};
    try {
      let call;
      if (generic) {
        const path = (mode==='dot'?'/.' : '/v1')+suffix;
        const view = writer.singleWriteClient(client);
        call = action==='delete' ? view.delete(path) : view.post(path,{body:{}});
      } else if (action==='cancel') call = reader.cancelBackgroundResponse(client,body,params);
      else if (action==='retrieve') call = reader.retrieveStoredResponse(client,body,params);
      else if (action==='items') call = writer.readResponseInputPage(client,'resp_a',{beta:true});
      else call = writer.deleteResponseOnce(client,'/v1/responses/resp_a?beta=true');
      if (mode==='late') headers.set('OpenAI-Beta',value);
      if (mode==='microtask') queueMicrotask(()=>headers.set('OpenAI-Beta',value));
      await call;
      assert.fail('Expected selector conflict or fixture 404');
    } catch (error) {
      if (error instanceof OpenAI.NotFoundError) assert.equal(sent.length,1);
      else {
        assert.match(error.message,/OpenAI-Beta/);
        assert.equal(sent.length,0);
      }
    }
    records[mode+'/'+action] = sent;
  }
}
console.log(JSON.stringify(records));

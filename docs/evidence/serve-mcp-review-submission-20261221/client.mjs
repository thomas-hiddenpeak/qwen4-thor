/** Run the same lost-POST paths using a generated OpenAI client and in-memory Fetch. */
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {resolve} from 'node:path';
import {pathToFileURL} from 'node:url';
import {singleWriteClient} from '../../../tools/serve_responses/write_client.mjs';
const [root,pkg] = process.argv.slice(2);
const {default:OpenAI} = await import(pathToFileURL(resolve(pkg,'index.mjs')));
const {version} = JSON.parse(readFileSync(resolve(pkg,'package.json')));
const api = await import(pathToFileURL(resolve(root,'tools/serve_responses/stream_client.mjs')));
const {rows,capabilities} = JSON.parse(readFileSync(0,'utf8'));
const sent=[], node={};
let row;
const client = new OpenAI({apiKey:'fixture',baseURL:'https://q4t.invalid/v1',maxRetries:1,
  fetch:async (url,options) => {
    const u = new URL(url);
    assert.equal(u.origin,'https://q4t.invalid');
    assert.equal(options.redirect,'error');
    sent.push([options.method,u.pathname+u.search,new Headers(options.headers).get('idempotency-key'),
      options.body ? JSON.parse(options.body) : null]);
    if (sent.length===1) return Response.json(row.prior);
    if (sent.length===2) throw new TypeError('lost after POST');
    assert.equal(sent.length,3);
    const reply = row.reply;
    return typeof reply==='string' ?
      new Response(reply,{headers:{'content-type':'text/event-stream'}}) :
      Response.json(reply,{status:row.status??200,headers:{'x-should-retry':'true'}});
  }});
for (const [name,sample] of Object.entries(rows)) {
  row = sample;
  if (!row.inspect && !api.responseMcpDecisions) continue;
  for (const beta of [false,true]) {
    const label = (beta?'beta-':'')+name;
    const key = 'lookup-'+label;
    sent.length = 0;
    const responseId = row.prior.id;
    let prior;
    try {
      prior = await api.retrieveStoredResponse(client,row.original,{responseId,beta});
    } catch (e) {
      if (!(row.inspect && e instanceof api.ResponseStreamProtocolError &&
          e.message.includes('already has a receipt'))) throw e;
      node[label] = ['consumed',[...sent],null];
      continue;
    }
    if (row.inspect) {
      node[label] = ['distinct',[...sent],null];
      continue;
    }
    let built;
    try {
      built = api.responseMcpDecisions(prior,row.review,{request:row.original,responseId,retrievalInclude:[]});
    } catch (e) {
      if (!(e instanceof api.ResponseStreamProtocolError)) throw e;
      node[label] = ['local',[...sent],null];
      continue;
    }
    const {input,mcpApprovalRequests} = built;
    assert.deepEqual(mcpApprovalRequests,[row.review[0].proposal]);
    assert.deepEqual(input,row.body.input);
    const body = {...row.body,input};
    const once = singleWriteClient(client);
    const named = beta && once.beta?.responses;
    const headers = {'Idempotency-Key':key};
    try {
      const options = beta && !named ? {headers,query:{beta:'true'}} : {headers};
      await (named || once.responses).create(body, options);
      assert.fail('write succeeded');
    } catch (e) {
      if (!(e instanceof OpenAI.APIConnectionError)) throw e;
      assert.equal(sent.length,2);
    }
    let stage, value=null;
    try {
      const reply = await api.recoverStoredResponse(client,body,{key,beta,capabilities,mcpApprovalRequests});
      assert.equal(reply.id,row.rid);
      assert.equal(reply.status,'completed');
      const item = reply.output[0];
      stage = item.status==='completed'?'approved':'denied';
      if (stage==='denied') assert.equal(item.error.content.code,'mcp_approval_denied');
      value = [reply.id,item.approval_request_id,item.arguments,item.status];
    } catch (e) {
      if (e instanceof api.ResponseStreamProtocolError) stage='protocol';
      else if (e instanceof OpenAI.APIError && e.status===row.status) stage=e.code;
      else throw e;
    }
    assert.equal(client.maxRetries,1);
    node[label] = [stage,[...sent],value];
  }
}
console.log(JSON.stringify({version,node}));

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
const {rows,capabilities,baseline} = JSON.parse(readFileSync(0,'utf8'));
const sent=[], node={};
let row,known;
const client = new OpenAI({apiKey:'fixture',baseURL:'https://q4t.invalid/v1',maxRetries:1,
  fetch:async (url,options) => {
    const u = new URL(url);
    assert.equal(u.origin,'https://q4t.invalid');
    assert.equal(options.redirect,'error');
    sent.push([options.method,u.pathname+u.search,new Headers(options.headers).get('idempotency-key'),
      options.body ? JSON.parse(options.body) : null]);
    if (sent.length===1 && !known) throw new TypeError('lost after POST');
    assert.ok(sent.length<=2);
    const reply = sent.length===1 ? row.first : row.reply;
    return typeof reply==='string' ?
      new Response(reply,{headers:{'content-type':'text/event-stream'}}) :
      Response.json(reply,{status:row.status??200,headers:{'x-should-retry':'true'}});
  }});
for (const [name,sample] of Object.entries(rows)) {
  row = sample;
  const {source:parent,mode,body} = row;
  known = mode==='resume'||mode==='get';
  const checks = {request:parent.request,responseId:parent.resource.id,toolHistory:parent.history};
  const items = new Map(Object.entries(parent.results));
  if (baseline) {
    api.responseMcpDecisions(parent.resource,parent.review,checks);
    if (items.size) api.responseToolOutputs(parent.resource,items,checks);
    assert.throws(() => api.verifiedResponseToolSubmission(parent.resource,items,body,checks),
      api.ResponseStreamProtocolError);
    assert.equal(sent.length,0);
    node[name] = 'unverified';
    continue;
  }
  const verify = (submitted,review) => api.verifiedResponseToolSubmission(
    parent.resource,items,submitted,{...checks,mcpDecisions:review});
  const reviewed = review => api.responseMcpDecisions(parent.resource,review,checks).mcpApprovalRequests;
  for (const beta of [false,true]) {
    const label = (beta?'beta-':'')+name;
    const key = 'lookup-'+label;
    sent.length = 0;
    const original = verify(body,parent.review);
    assert.deepEqual(original,body);
    assert.notEqual(original,body);
    const local = reviewed(parent.review);
    const once = singleWriteClient(client);
    const named = beta && once.beta?.responses;
    const headers = {'Idempotency-Key':key};
    let cursor = new api.ResponseStreamCursor();
    try {
      const options = beta && !named ? {headers,query:{beta:'true'}} : {headers};
      const events = await (named || once.responses).create(original, options);
      await api.readResponseTerminal(events,{cursor,request:original,mcpApprovalRequests:local});
      assert.fail('expected interruption');
    } catch (e) {
      if (known) {
        if (!(e instanceof api.ResponseStreamProtocolError)) throw e;
        assert.equal(cursor.response_id,row.rid);
        assert.equal(cursor.sequence_number,row.position);
        assert.equal(cursor.terminal,false);
      } else if (!(e instanceof OpenAI.APIConnectionError)) throw e;
    }
    assert.equal(sent.length,1);
    const before = [cursor.sequence_number,cursor.terminal];
    let stage='local',value=null;
    try {
      const review = row.altered ?? parent.review;
      const submitted = structuredClone(row.changed ?? body);
      const change = row.cursor_change;
      if (change==='order') submitted.input.reverse();
      const checked = verify(submitted,review);
      assert.deepEqual(checked,submitted);
      const mcpApprovalRequests = reviewed(review);
      if (mode==='resume') {
        stage='cursor';
        const signing = {key:Buffer.alloc(32,107),scope:'offline-'+label};
        const token=cursor.checkpoint(signing);
        if (change==='scope') signing.scope += '-other';
        if (change==='request') checked.metadata = {tag:'other'};
        if (change==='proposal') mcpApprovalRequests[0].arguments += ' ';
        cursor = api.ResponseStreamCursor.fromCheckpoint(token,{...signing,responseId:row.rid});
      }
      stage='protocol';
      const reply = mode==='get' ?
        await api.retrieveStoredResponse(client,checked,{beta,responseId:cursor.response_id,mcpApprovalRequests}) :
        mode==='resume' ? await api.resumeStoredResponse(client,checked,{beta,cursor,mcpApprovalRequests}) :
        await api.recoverStoredResponse(client,checked,{key,capabilities,beta,mcpApprovalRequests});
      assert.equal(reply.id,row.rid);
      assert.equal(reply.status,'completed');
      const item = reply.output[0];
      stage = item.status==='completed'?'approved':'denied';
      if (stage==='denied') assert.equal(item.error.content.code,'mcp_approval_denied');
      value = [reply.id,item.approval_request_id,item.arguments,item.status];
    } catch (e) {
      if (e instanceof OpenAI.APIError && e.status===row.status) stage=e.code;
      else if (!(e instanceof api.ResponseStreamProtocolError)) throw e;
      else if (mode==='resume' && stage==='protocol' && sent.length===1) stage='cursor';
    }
    assert.equal(client.maxRetries,1);
    node[label]=[stage,[...sent],before,[cursor.sequence_number,cursor.terminal],value];
  }
}
console.log(JSON.stringify({version,node}));

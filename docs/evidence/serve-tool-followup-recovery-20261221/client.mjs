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
  const append = mode==='append';
  known = mode==='resume'||mode==='get';
  for (const beta of (append ? [false] : [false,true])) {
    const label = (beta?'beta-':'')+name;
    const key = 'lookup-'+label;
    sent.length = 0;
    const checks = {request:parent.request,responseId:parent.resource.id,toolHistory:parent.history,
      confirmedCallIds:parent.confirmed};
    const items = new Map(Object.entries(parent.results));
    const built = api.responseToolOutputs(parent.resource,items,checks);
    assert.deepEqual(built,parent.expected);
    const ready = api.verifiedResponseToolSubmission;
    const original = ready ? ready(parent.resource,items,body,{...checks,conversationId:row.owner}) :
      structuredClone(body);
    assert.deepEqual(original,body);
    const once = singleWriteClient(client);
    const headers = {'Idempotency-Key':key};
    const cursor = new api.ResponseStreamCursor();
    try {
      if (append) await once.conversations.items.create(row.owner,original,{headers});
      else {
        const named = beta && once.beta?.responses;
        const options = beta && !named ? {headers,query:{beta:'true'}} : {headers};
        const events = await (named || once.responses).create(original, options);
        await api.readResponseTerminal(events,{cursor,request:body});
      }
      assert.fail('short first write completed');
    } catch (e) {
      if (known) {
        if (!(e instanceof api.ResponseStreamProtocolError)) throw e;
        assert.equal(cursor.response_id,row.rid);
        assert.equal(cursor.sequence_number,0);
        assert.equal(cursor.terminal,false);
      } else if (!(e instanceof OpenAI.APIConnectionError)) throw e;
    }
    assert.equal(sent.length,1);
    const before = [cursor.sequence_number,cursor.terminal];
    const owner = row.local_owner ?? row.owner;
    const submitted = structuredClone(row.changed ?? body);
    let stage='local',value=null;
    if (!ready && ('changed' in row || 'local_owner' in row)) {
      node[label]=['manual',[...sent],before,before,null];
      continue;
    }
    try {
      const checked = ready ? ready(parent.resource,items,submitted,{...checks,conversationId:owner}) : submitted;
      assert.deepEqual(checked,submitted);
      stage='protocol';
      if (append) {
        const reply=await api.recoverStoredWrite(client,'/v1/conversations/'+owner+'/items',checked,{key,capabilities});
        value=reply.data.map(r=>r.call_id);
        stage='receipt';
      } else {
        const reply=await (mode==='get' ?
          api.retrieveStoredResponse(client,checked,{responseId:cursor.response_id,beta}) :
          mode==='resume' ? api.resumeStoredResponse(client,checked,{cursor,beta}) :
          api.recoverStoredResponse(client,checked,{key,capabilities,beta,
            responseId:name.endsWith('-id') ? row.rid : undefined}));
        assert.equal(reply.id,row.rid);
        assert.equal(reply.status,'completed');
        value=JSON.parse(api.responseStructuredText(reply,{request:checked}));
        stage=Object.keys(value).length===Object.keys(row.answer).length &&
          Object.entries(row.answer).every(([k,v])=>value[k]===v) ? 'answer' : 'quality';
      }
    } catch(e) {
      if (e instanceof api.ResponsePending) {
        assert.equal(e.response_id,row.rid);
        assert.equal(e.status,'queued');
        stage='pending';
        value=e.response_id;
      } else if (e instanceof OpenAI.APIError && e.status===409) stage=e.code;
      else if (!(e instanceof api.ResponseStreamProtocolError)) throw e;
    }
    assert.equal(client.maxRetries,1);
    node[label]=[stage,[...sent],before,[cursor.sequence_number,cursor.terminal],value];
  }
}
console.log(JSON.stringify({version,node}));

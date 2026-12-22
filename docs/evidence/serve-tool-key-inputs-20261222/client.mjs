import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {resolve} from 'node:path';
import {pathToFileURL} from 'node:url';
const [root,pkg] = process.argv.slice(2);
const {default:OpenAI} = await import(pathToFileURL(resolve(pkg,'index.mjs')));
const {version} = JSON.parse(readFileSync(resolve(pkg,'package.json')));
const src = file => import(pathToFileURL(resolve(root,'tools/serve_responses/'+file)));
const {recoverToolFollowup} = await src('tool_input_recovery.mjs');
const api = await src('stream_client.mjs');
const node = {};
for (const [name,fixture] of Object.entries(JSON.parse(readFileSync(0,'utf8')))) {
  for (const beta of [false,true]) {
    const row = structuredClone(fixture), sent = [];
    const {source,body} = row;
    const results = new Map(Object.entries(source.results));
    for (const batch of row.appends ?? []) batch.results = new Map(Object.entries(batch.results));
    const client = new OpenAI({apiKey:'fixture',baseURL:'https://q4t.invalid/v1',maxRetries:2,
      fetch:async (url,options) => {
        const u = new URL(url), headers = new Headers(options.headers);
        assert.equal(u.origin,'https://q4t.invalid');
        assert.equal(options.redirect,'error');
        assert.equal(headers.get('authorization'),'Bearer fixture');
        assert.ok(sent.length < 8);
        sent.push([options.method,u.pathname+u.search,headers.get('idempotency-key'),
          options.body ? JSON.parse(options.body) : null]);
        if (sent.length === 1 && name.endsWith('/snapshot')) {
          client.apiKey = 'other';
          client.baseURL = 'https://other.invalid/v1';
          row.body.input.length = 0;
          row.before.items.length = 0;
          results.clear();
        }
        const payload = sent.length === 1 ? row.reply : row.pages[sent.length-2];
        if (payload === 'disconnect') throw new TypeError('lost');
        if (typeof payload === 'string') return new Response(payload,{headers:{'content-type':'text/event-stream'}});
        return Response.json(payload,{status:row.status ?? 200,headers:{'x-should-retry':'true'}});
      }});
    let value;
    try {
      const reply = await recoverToolFollowup(client,source.resource,results,body,{
        key:row.key,capabilities:row.capabilities,request:source.request,responseId:source.resource.id,
        before:row.before,submissionTargets:row.proof,toolHistory:source.history,mcpDecisions:source.review,
        confirmedAppends:row.appends,beta,limit:row.limit,maxPages:row.budget
      });
      assert.equal(reply.id,row.rid);
      assert.equal(reply.status,'completed');
      if (source.review) {
        assert.equal(reply.output.length,2);
        const [call,message] = reply.output, part = message.content[0];
        value = [call.approval_request_id,call.status,part.type,part.type === 'refusal' ? part.refusal : part.text];
      } else {
        value = JSON.parse(api.responseStructuredText(reply,{request:fixture.body}));
      }
    } catch (error) {
      if (error instanceof OpenAI.APIConnectionError) value = 'disconnect';
      else if (error instanceof OpenAI.APIError && error.status === 409) value = 'conflict';
      else if (error instanceof api.ResponsePending) {
        assert.equal(error.response_id,row.rid);
        assert.equal(error.status,'queued');
        value = 'pending';
      } else if (error instanceof api.ResponseStreamProtocolError) {
        if (name === 'receipt/truncated') assert.equal(error.response_id,row.rid);
        if (name === 'receipt/truncated-parent') assert.equal(error.response_id,undefined);
        value = 'rejected';
      } else if (name.endsWith('/wrong-page') && error.constructor === TypeError &&
          error.message === 'Unexpected history item') value = 'rejected';
      else throw error;
    }
    node[(beta?'beta-':'')+name] = [value,sent];
  }
}
console.log(JSON.stringify({version,node}));

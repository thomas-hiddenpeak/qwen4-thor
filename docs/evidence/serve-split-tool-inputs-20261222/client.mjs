import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {resolve} from 'node:path';
import {pathToFileURL} from 'node:url';
const [root,pkg] = process.argv.slice(2);
const {default:OpenAI} = await import(pathToFileURL(resolve(pkg,'index.mjs')));
const {version} = JSON.parse(readFileSync(resolve(pkg,'package.json')));
const src = file => import(pathToFileURL(resolve(root,'tools/serve_responses/'+file)));
const {readToolFollowup} = await src('tool_input_recovery.mjs');
const {responseStructuredText,ResponseStreamProtocolError} = await src('stream_client.mjs');
const node = {};
for (const [label,sample] of Object.entries(JSON.parse(readFileSync(0,'utf8')))) {
  for (const beta of [false,true]) {
    const row=structuredClone(sample), sent = [];
    const client = new OpenAI({apiKey:'fixture',baseURL:'https://q4t.invalid/v1',maxRetries:2,
      fetch:async (url,options) => {
        const u = new URL(url);
        assert.equal(u.origin,'https://q4t.invalid');
        assert.equal(options.redirect,'error');
        assert.equal(options.method,'GET');
        assert.ok(!options.body);
        assert.ok(sent.length < 8);
        sent.push(u.pathname + u.search);
        if (label.endsWith('/snapshot')) {
          assert.equal(new Headers(options.headers).get('Authorization'),'Bearer fixture');
          if (sent.length === 1) {
            client.apiKey = 'changed';
            client.baseURL = 'https://other.invalid/v1';
            row.proof.call_ids.reverse();
            row.before.items.length = 0;
            row.body.input.length = 0;
            row.appends.length = 0;
            results.clear();
          }
        }
        if (sent.length === 1) return Response.json(row.reply);
        const page = row.pages[sent.length-2];
        if (page === 'disconnect') throw new TypeError('input page lost');
        return Response.json(page);
      }});
    const {source,body} = row;
    const results = new Map(Object.entries(source.results));
    for (const batch of row.appends ?? []) {
      if (batch.results) batch.results = new Map(Object.entries(batch.results));
    }
    let value;
    try {
      const reply = await readToolFollowup(client,source.resource,results,body,{
        request:source.request,responseId:source.resource.id,followupId:row.rid,before:row.before,
        submissionTargets:row.proof,toolHistory:source.history,mcpDecisions:source.review,
        confirmedAppends:row.appends,beta,limit:row.limit,maxPages:row.budget
      });
      if (source.review) {
        assert.equal(reply.output.length,2);
        const [call,message] = reply.output, part = message.content[0];
        value = [call.approval_request_id,call.status,part.type,part.type === 'refusal' ? part.refusal : part.text];
      } else {
        value = JSON.parse(responseStructuredText(reply,{request:sample.body}));
      }
    } catch(e) {
      if (e instanceof OpenAI.APIConnectionError) value = 'disconnect';
      else if (e instanceof ResponseStreamProtocolError) value = 'rejected';
      else if (label === 'video/custom-no-status' && e.constructor === TypeError &&
          e.message === 'Unexpected history item') value = 'rejected';
      else throw e;
    }
    node[(beta?'beta-':'')+label] = [value,sent];
  }
}
console.log(JSON.stringify({version,node}));

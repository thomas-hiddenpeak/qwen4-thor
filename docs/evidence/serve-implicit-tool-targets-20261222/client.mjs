/** Recover only the original operation. No generation POST or tool invocation. */
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {resolve} from 'node:path';
import {pathToFileURL} from 'node:url';
const [root,pkg] = process.argv.slice(2);
const {default:OpenAI} = await import(pathToFileURL(resolve(pkg,'index.mjs')));
const {version} = JSON.parse(readFileSync(resolve(pkg,'package.json')));
const api = await import(pathToFileURL(resolve(root,'tools/serve_responses/stream_client.mjs')));
const {rows,capabilities} = JSON.parse(readFileSync(0,'utf8'));
const seen=[], node={};
let sample;
const client = new OpenAI({apiKey:'fixture',baseURL:'https://q4t.invalid/v1',maxRetries:1,
  fetch:async (url,options) => {
    const u = new URL(url);
    assert.equal(u.origin,'https://q4t.invalid');
    assert.equal(options.redirect,'error');
    assert.equal(seen.length,0);
    seen.push([options.method,u.pathname+u.search,new Headers(options.headers).get('idempotency-key'),
      options.body ? JSON.parse(options.body) : null]);
    return Response.json(sample.reply);
  }});
for (const [name,row] of Object.entries(rows)) {
  sample = row;
  const {source,body,mode,owner} = row;
  const append = mode === 'append';
  for (const beta of (append ? [false] : [false,true])) {
    const label = (beta ? 'beta-' : '') + name;
    seen.length = 0;
    const saved = structuredClone(row.targets), original = structuredClone(body);
    const lookup = {key:'lookup-'+label,capabilities};
    let stage = append ? 'protocol' : 'local', value = null;
    try {
      if (row.raw_lookup) {
        await api.recoverStoredResponse(client,original,{...lookup,beta});
        assert.fail('local controls accepted');
      }
      if (append) {
        const path = '/v1/conversations/'+owner+'/items';
        const page = await api.recoverStoredWrite(client,path,original,{...lookup,storedToolItems:saved.stored_items});
        saved.resolved_items = page.data;
        stage = 'binding';
      }
      const checked = api.verifiedResponseToolSubmission(source.resource,new Map(Object.entries(source.results)),
        original,{request:source.request,responseId:source.resource.id,toolHistory:source.history,
          confirmedCallIds:source.confirmed,conversationId:owner,submissionTargets:saved});
      assert.deepEqual(checked,body);
      assert.notEqual(checked,original);
      if (append) {
        stage='receipt';
        value=saved.resolved_items.map(item => item.call_id);
      } else {
        stage='protocol';
        const reply = await (mode==='get' ?
          api.retrieveStoredResponse(client,checked,{beta,responseId:row.rid}) :
          api.recoverStoredResponse(client,checked,{...lookup,beta}));
        assert.equal(reply.id,row.rid);
        assert.equal(reply.status,'completed');
        value=JSON.parse(api.responseStructuredText(reply,{request:checked}));
        stage='answer';
      }
    } catch(e) {
      if (!(e instanceof api.ResponseStreamProtocolError)) throw e;
    }
    assert.deepEqual(original,body);
    node[label]=[stage,[...seen],value];
  }
}
console.log(JSON.stringify({version,node}));

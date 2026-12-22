/** Exercise the public GET path on a generated client and a private Fetch. */
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {resolve} from 'node:path';
import {pathToFileURL} from 'node:url';
const [root,pkg] = process.argv.slice(2);
const {default:OpenAI} = await import(pathToFileURL(resolve(pkg,'index.mjs')));
const {version} = JSON.parse(readFileSync(resolve(pkg,'package.json')));
const api = await import(pathToFileURL(resolve(root,'tools/serve_responses/stream_client.mjs')));
const {parent,body,request,results,after,history,cases,answer} = JSON.parse(readFileSync(0,'utf8'));
const sent = [], node = {};
const client = new OpenAI({apiKey:'fixture',baseURL:'https://q4t.invalid/v1',maxRetries:0,
  fetch:async (url,options) => {
    const u = new URL(url);
    assert.equal(u.origin,'https://q4t.invalid');
    assert.equal(options.method,'GET');
    sent.push(u.pathname + u.search);
    return Response.json(after);
  }});
for (const beta of [false,true]) {
  for (const [label,change] of Object.entries(cases)) {
    sent.length = 0;
    const submitted = {...body,input:[{...body.input[0],...change}]};
    let state = 'local';
    try {
      const saved = api.verifiedResponseToolSubmission(parent,new Map(Object.entries(results)),submitted,
        {request,responseId:parent.id});
      assert.deepEqual(saved,submitted);
      state = 'read';
      const reply = await api.retrieveStoredResponse(client,saved,{responseId:after.id,beta,toolHistory:history});
      assert.deepEqual(JSON.parse(api.responseStructuredText(reply,{request:saved})),answer);
      state = 'answer';
    } catch (e) {
      if (!(e instanceof api.ResponseStreamProtocolError)) throw e;
      if (state==='read') assert.match(e.message,/Program child result identity changed|Invalid program child result/);
    }
    node[(beta?'beta-':'')+label] = [state,[...sent]];
  }
}
console.log(JSON.stringify({version,node}));

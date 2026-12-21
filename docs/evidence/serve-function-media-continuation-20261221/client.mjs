/** Check the SDK JSON body after building and reconciling each original result. */
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {resolve} from 'node:path';
import {pathToFileURL} from 'node:url';
const [root,pkg] = process.argv.slice(2);
const {default: OpenAI} = await import(pathToFileURL(resolve(pkg,'index.mjs')));
const {version} = JSON.parse(readFileSync(resolve(pkg,'package.json')));
const api = await import(pathToFileURL(resolve(root,'tools/serve_responses/stream_client.mjs')));
const cases = JSON.parse(readFileSync(0,'utf8'));
const node = {}, sent = [];
const client = new OpenAI({baseURL:'https://q4t.invalid/v1', apiKey:'fixture', maxRetries:0,
  fetch:async (url,opts) => {
    const u = new URL(url);
    assert.equal(u.origin, 'https://q4t.invalid');
    sent.push([opts.method,u.pathname+u.search,JSON.parse(opts.body)]);
    return Response.json({});
  }});
for (const [key,row] of Object.entries(cases)) {
  const original = structuredClone(row);
  const {resource,request,history:toolHistory,body} = row;
  const results = new Map(Object.entries(row.results));
  const append = row.route === 'append';
  const options = {request,responseId:resource.id,toolHistory};
  if (append) options.conversationId = 'conv_test';
  let built = false, checked = false, payload;
  try {
    const items = api.responseToolOutputs(resource,results,options);
    assert.deepEqual(items, append ? body.items : body.input);
    built = true;
  } catch (e) {
    if (!(e instanceof api.ResponseStreamProtocolError)) throw e;
  }
  try {
    payload = api.verifiedResponseToolSubmission(resource,results,body,options);
    assert.deepEqual(payload,body);
    checked = true;
  } catch (e) {
    if (!(e instanceof api.ResponseStreamProtocolError)) throw e;
  }
  assert.deepEqual(row, original);
  for (const beta of append ? [false] : [false,true]) {
    sent.length = 0;
    if (built && checked) {
      if (append) await client.conversations.items.create('conv_test',payload);
      else await client.responses.create(payload,{query:beta ? {beta:'true'} : {}});
    }
    node[(beta ? 'beta/' : 'standard/')+key] = [built,checked,sent.slice()];
    assert.deepEqual(row, original);
  }
}
console.log(JSON.stringify({version,node}));

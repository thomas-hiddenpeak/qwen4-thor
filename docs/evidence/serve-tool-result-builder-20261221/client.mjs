/** Exercise the installed Node SDKs with an in-memory Fetch response. */
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {resolve} from 'node:path';
import {pathToFileURL} from 'node:url';
const [root, pkg] = process.argv.slice(2);
const {default:OpenAI} = await import(pathToFileURL(resolve(pkg,'index.mjs')));
const {version} = JSON.parse(readFileSync(resolve(pkg,'package.json')));
const api = await import(pathToFileURL(resolve(root,'tools/serve_responses/stream_client.mjs')));
const cases = JSON.parse(readFileSync(0,'utf8'));
const output = {}, sent = [];
let row;
const client = new OpenAI({baseURL:'https://q4t.invalid/v1', apiKey:'fixture', maxRetries:0,
  fetch:async (url, opts) => {
    const u = new URL(url);
    assert.equal(u.origin,'https://q4t.invalid');
    sent.push([opts.method,u.pathname+u.search,opts.body ? JSON.parse(opts.body) : null]);
    return Response.json(opts.method === 'GET' ? row.resource : {});
  }});
for (const beta of [false,true]) {
  for (const [key, fixture] of Object.entries(cases)) {
    row = fixture;
    if (row.conversation && beta) continue;
    const request = row.request, responseId = row.resource.id;
    const name = (beta ? 'beta-' : 'standard-') + key;
    sent.length = 0;
    let stage = 'read', items;
    try {
      const resource = row.get ? await api.retrieveStoredResponse(client,request,{responseId,beta}) : row.resource;
      if (!api.responseToolOutputs) {
        const ids = api.responseClientCalls(resource,{request}).map(x => x.call_id);
        output[name] = ['calls',ids,[...sent]];
        continue;
      }
      stage = 'build';
      items = api.responseToolOutputs(resource,new Map(Object.entries(row.results)),
        {request,responseId:row.expected_id ?? responseId,confirmedCallIds:row.confirmed,toolHistory:row.history});
    } catch (e) {
      if (!(e instanceof api.ResponseStreamProtocolError)) throw e;
      output[name] = [stage,null,[...sent]];
      continue;
    }
    assert.deepEqual(items,row.expected,name);
    if (row.conversation) {
      await client.conversations.items.create(row.conversation,{items});
    } else {
      await client.responses.create({model:'qwen3.8-flash-next',input:items,previous_response_id:responseId},
        {query:beta ? {beta:'true'} : {}});
    }
    output[name] = ['built',items,[...sent]];
  }
}
console.log(JSON.stringify({version, node:output}));

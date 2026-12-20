import assert from 'node:assert/strict';
import {createHash} from 'node:crypto';
import fs from 'node:fs';
import path from 'node:path';
import {pathToFileURL} from 'node:url';

const [sdkPath, readerPath, source] = process.argv.slice(2);
const {default: OpenAI} = await import(pathToFileURL(path.join(sdkPath, 'index.mjs')));
const api = await import(pathToFileURL(readerPath));
const digest = value => createHash('sha256').update(JSON.stringify(value)).digest('hex');
const results = {};
for (const row of JSON.parse(fs.readFileSync(source))) {
  const sent = [];
  const url = '/responses/compact'+(row.query ? '?'+row.query : '');
  const sdk = new OpenAI({apiKey:'fixture',baseURL:'https://q4t.invalid/v1',maxRetries:2,
    fetch:async (input, options) => {
      const endpoint = new URL(input);
      const target = endpoint.pathname+endpoint.search;
      const body = JSON.parse(options.body);
      assert.equal(endpoint.origin,'https://q4t.invalid');
      assert.equal(target, sent.length ? '/v1/responses' : '/v1'+url);
      assert.equal(options.method,'POST');
      assert.equal(options.redirect,'error');
      sent.push([target,digest(body)]);
      if (sent.length === 1) {
        assert.deepEqual(body, row.request);
        return new Response(row.raw, {headers:{'content-type':'application/json'}});
      }
      assert.equal(sent.length, 2);
      assert.deepEqual(body, row.resume ?? {model:row.request.model, input:JSON.parse(row.raw).output, store:false});
      return Response.json(row.reply ?? {id:'offline'});
    }});
  const opts = {maxRetries:0,fetchOptions:{redirect:'error'}};
  const request = row.query ? sdk.post(url,{...opts,body:row.request}) : sdk.responses.compact(row.request,opts);
  let window;
  try {
    window = await api.readCompactWindow(request);
  } catch (error) {
    if (!(error instanceof api.ResponseStreamProtocolError)) throw error;
    assert.equal(sent.length,1);
    results[row.key] = {accepted:false,sent};
    continue;
  }
  assert.deepEqual(window,JSON.parse(row.raw));
  const body = row.resume ? {...row.resume,input:[...window.output,...row.resume.input.slice(window.output.length)]}
    : {model:row.request.model,input:window.output,store:false};
  const answer = await sdk.post('/responses',{...opts,body});
  assert.deepEqual(answer,row.reply ?? {id:'offline'});
  assert.equal(sent.length,2);
  results[row.key] = {accepted:true,sent};
}
console.log(JSON.stringify(results));

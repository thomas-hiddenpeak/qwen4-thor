import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import {pathToFileURL} from 'node:url';
const dir = path.resolve(process.argv[2]);
const load = name => import(pathToFileURL(path.join(dir,name+'.mjs')));
const {default: OpenAI} = await load('node_modules/openai/index');
const {archive} = await load('archive');
const {ResponseStreamProtocolError} = await load('stream_client');
const {continueCompact} = await load('client');
const rows = JSON.parse(fs.readFileSync(path.join(dir,'cases.json')));
const observations = {};
for (const row of rows) {
  const {window, key, query, request} = row;
  if (!row.archive && !key.endsWith('-public') && !key.includes('/native-')) continue;
  const raw = JSON.stringify(window);
  const saved = new Response(raw,{headers:{'Content-Type':'Application/JSON'}});
  const copy = await archive(saved);
  assert.deepEqual(copy, window);
  assert.equal(saved.bodyUsed, false);
  assert.equal(await saved.text(),raw);
  const sent = [];
  if (row.archive) {
    const sdk = new OpenAI({apiKey:'fixture',baseURL:'https://q4t.invalid/v1',
      fetch:async(url, opts)=>{
        sent.push(url);
        assert.equal(url,'https://q4t.invalid/v1/responses/compact'+(query ? '?'+query : ''));
        assert.equal(opts.redirect,'error');
        assert.deepEqual(JSON.parse(opts.body),{model:request.model,input:request.input});
        return Response.json(window);
      }});
    await assert.rejects(continueCompact(sdk,request.model,request.input,!!query),
      ResponseStreamProtocolError);
    assert.equal(sent.length,1);
  }
  observations[key]={states:copy.output.filter(i=>i.type.startsWith('custom_tool_call'))
    .map(i=>i.status ?? null),sent};
}
console.log(JSON.stringify(observations));

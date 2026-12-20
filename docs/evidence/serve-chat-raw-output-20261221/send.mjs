// Use the SDK fetch adapter and require one exact request per operation.
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {resolve} from 'node:path';
import {pathToFileURL} from 'node:url';
const [folder,sdk,label] = process.argv.slice(2);
const {ChatClient,ProtocolError} = await import(pathToFileURL(resolve(folder,'tools/examples/js/chat_client.mjs')));
const {default:OpenAI} = await import(pathToFileURL(resolve(sdk,'index.mjs')));
assert.equal('node-'+JSON.parse(readFileSync(resolve(sdk,'package.json'))).version,label);
const data = JSON.parse(readFileSync(0,'utf8')), observations = {};
const capabilities = JSON.parse(data.caps);
for (const [name,row] of Object.entries(data.rows)) {
  const sent = [], body = structuredClone(row.request);
  const client = new ChatClient(OpenAI,{baseURL:'https://q4t.invalid/v1',apiKey:'fixture',
    fetchImpl:async (url,init) => {
      assert.equal(sent.length,0);
      assert.equal(String(url),'https://q4t.invalid/v1/chat/completions');
      assert.equal(init.method,'POST');
      assert.equal(new Headers(init.headers).get('idempotency-key'),row.mode==='plain'?null:row.key);
      assert.deepEqual(JSON.parse(init.body),row.mode==='lookup'?{...row.request,q4t_replay_only:true}:row.request);
      sent.push(row.mode);
      return new Response(row.wire,{status:row.status,headers:{
        'Content-Type':row.mime,'X-Q4T-Chat-History':row.tag}});
    }});
  let outcome;
  try {
    const opts = {key:row.key,capabilities,withHistoryId:true};
    let result;
    if (row.mode==='plain') result = await client.chat(body);
    else {
      const value = row.mode==='lookup'
        ? await client.recoverStoredCompletion(body,{...opts,completionId:row.id,expectedHistoryId:row.tag,
          receivedSse:row.prefix?Buffer.from(row.prefix):undefined})
        : await client.createStoredCompletion(body,opts);
      assert.equal(value.historyId,row.tag);
      result = value.completion;
    }
    assert.equal(result.id,row.id);
    outcome = [result.finish_reason,result.message];
  } catch (error) {
    if (error instanceof ProtocolError) outcome='invalid';
    else if ([409,503].includes(error.status)) outcome=[error.status,error.code];
    else throw error;
  }
  assert.deepEqual(body,row.request);
  observations[name]=[sent,outcome];
}
console.log(JSON.stringify(observations));

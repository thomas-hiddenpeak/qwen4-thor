import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {resolve} from 'node:path';
import {pathToFileURL} from 'node:url';

const [root,pkg] = process.argv.slice(2);
const chat = await import(pathToFileURL(resolve(root,'tools/examples/js/chat_client.mjs')));
const reader = await import(pathToFileURL(resolve(root,'tools/serve_responses/stream_client.mjs')));
const {default: OpenAI} = await import(pathToFileURL(resolve(pkg,'index.mjs')));
const {version} = JSON.parse(readFileSync(resolve(pkg,'package.json')));
const capabilities = {application_state:{stored_write_receipts:{
  header:'Idempotency-Key', match:'same_client_key_target_and_body',
  lookup_field:'q4t_replay_only', lookup_value:true, missing_receipt:'stored_write_outcome_unknown',
  post_paths:['/v1/chat/completions/{completion_id}']}}};
const body = {metadata:{topic:'audit'}}, target = '/v1/chat/completions/';

function read(row,key) {
  const {result} = (key==='reply' ? chat.parseJsonWire : chat.parseSseWire)(Buffer.from(row[key]));
  if (row.tool) {
    const call = row.tool[0];
    assert.deepEqual(result.message.tool_calls,row.tool);
    const sent = chat.appendToolResults([],result,{[call.id]:'fixture'});
    assert.deepEqual(sent[0].tool_calls,row.tool);
    assert.equal(sent[1].tool_call_id,call.id);
  }
  if (['content','refusal'].includes(row.family)) {
    const item = result.logprobs[row.family][0];
    for (const token of [item,item.top_logprobs[0]]) {
      assert.equal(token.logprob,-0.1234567890123456);
      assert.deepEqual(token.bytes,[65]);
    }
  }
  assert.equal(result.created,1794101918);
  assert.equal(result.usage.total_tokens,453);
  return true;
}

const node = {};
for (const [name,row] of Object.entries(JSON.parse(readFileSync(0,'utf8')))) {
  const values = node[name] = {};
  for (const key of (row.reply ? ['reply','sse'] : ['sse'])) {
    try {
      values[key] = read(row,key);
    } catch (error) {
      if (!(error instanceof chat.ProtocolError)) throw error;
      values[key] = error.message;
    }
  }
  if (!row.reply) continue;
  const original = structuredClone(body), called = [];
  const sdk = new OpenAI({baseURL:'https://q4t.invalid/v1',apiKey:'fixture',maxRetries:2,
    fetch:async (url,init) => {
      called.push(init.method);
      const headers = new Headers(init.headers);
      assert.equal(new URL(url).href,'https://q4t.invalid'+target+row.id);
      assert.equal(headers.get('x-stainless-retry-count'),'0');
      assert.equal(init.redirect,'error');
      assert.equal(headers.get('idempotency-key'),'saved');
      assert.deepEqual(JSON.parse(init.body),{...original,q4t_replay_only:true});
      return new Response(row.reply,{headers:{'content-type':'application/json'}});
    }});
  try {
    const reply = await reader.recoverStoredWrite(sdk,target+row.id,body,{capabilities,key:'saved'});
    assert.deepEqual(reply,JSON.parse(row.reply));
    values.metadata = true;
  } catch (error) {
    if (!(error instanceof reader.ResponseStreamProtocolError)) throw error;
    values.metadata = error.message;
  }
  assert.deepEqual(called,['POST']);
  assert.deepEqual(body,original);
}
console.log(JSON.stringify({tag:'node-'+version,node}));

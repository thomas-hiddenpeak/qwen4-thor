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
const body = {metadata:{topic:'audit'}}, target = '/v1/chat/completions/audit';

function offsets(msg) {
  const citation = msg.annotations[1].url_citation;
  return [citation.start_index,citation.end_index];
}
function read(row,key) {
  if (['plain','mixed','pages'].includes(key)) {
    const data = chat.parseJson(row[key],{exactNumbers:true}), before = chat.stringifyJson(data);
    const messages = key==='pages' ? chat.restoreStoredMessages(row.cid,data,{expectedCount:6}) : [data];
    const saved = chat.stringifyJson(messages);
    const sent = chat.makeRequest(messages).messages;
    assert.equal(chat.stringifyJson(data),before);
    assert.equal(chat.stringifyJson(messages),saved);
    return offsets(sent[key==='pages' ? 1 : 0]);
  }
  const {result} = (key==='reply' ? chat.parseJsonWire : chat.parseSseWire)(Buffer.from(row[key]));
  return offsets(chat.makeRequest(chat.appendFinal([],result)).messages[0]);
}

const node = {};
for (const [name,row] of Object.entries(JSON.parse(readFileSync(0,'utf8')))) {
  const values = node[name] = {};
  for (const key of ['plain','mixed','pages','reply','sse']) {
    try {
      values[key] = read(row,key);
    } catch (error) {
      if (!(error instanceof chat.ProtocolError)) throw error;
      values[key] = error.message;
    }
  }
  const original = structuredClone(body), called = [];
  const sdk = new OpenAI({baseURL:'https://q4t.invalid/v1',apiKey:'fixture',maxRetries:2,
    fetch:async (url,init) => {
      called.push(init.method);
      const headers = new Headers(init.headers);
      assert.equal(new URL(url).href,'https://q4t.invalid'+target);
      assert.equal(headers.get('x-stainless-retry-count'),'0');
      assert.equal(init.redirect,'error');
      assert.equal(headers.get('idempotency-key'),'saved');
      assert.deepEqual(JSON.parse(init.body),{...original,q4t_replay_only:true});
      return new Response(row.reply,{headers:{'content-type':'application/json'}});
    }});
  try {
    const reply = await reader.recoverStoredWrite(sdk,target,body,{capabilities,key:'saved'});
    assert.deepEqual(reply,JSON.parse(row.reply));
    values.metadata = offsets(reply.choices[0].message);
  } catch (error) {
    if (!(error instanceof reader.ResponseStreamProtocolError)) throw error;
    values.metadata = error.message;
  }
  assert.deepEqual(called,['POST']);
  assert.deepEqual(body,original);
}
console.log(JSON.stringify({tag:'node-'+version,node}));

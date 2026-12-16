import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {resolve} from 'node:path';
import {pathToFileURL} from 'node:url';
const [folder, sdk, label] = process.argv.slice(2);
const { ChatClient, ProtocolError } = await import(pathToFileURL(resolve(folder,'tools/examples/js/chat_client.mjs')));
const { default: OpenAI } = await import(pathToFileURL(resolve(sdk,'index.mjs')));
assert.equal('node-'+JSON.parse(readFileSync(resolve(sdk,'package.json'))).version,label);
const data = JSON.parse(readFileSync(0,'utf8'));
const rows = [];
for (const row of data.rows) {
  const sent = [];
  const client = new ChatClient(OpenAI, { baseURL:'https://q4t.invalid/v1', apiKey:'fixture',
    fetchImpl:async (url, init) => {
      assert.equal(String(url),'https://q4t.invalid/v1/chat/completions');
      assert.equal(init.method,'POST');
      assert.equal(new Headers(init.headers).get('authorization'),'Bearer fixture');
      assert.equal(new Headers(init.headers).get('idempotency-key'),row.key);
      assert.deepEqual(JSON.parse(init.body),row.sent);
      sent.push(row.lookup?'lookup':'create');
      return new Response(row.raw,{status:row.status,headers:{'Content-Type':row.media}});
    }});
  const capabilities = JSON.parse(data.caps);
  if (row.unsupported) delete capabilities.application_state.stored_chat_creation_receipt;
  const options = {key:row.key,capabilities};
  const body = structuredClone(row.original);
  let outcome;
  try {
    const result = row.lookup ? await client.recoverStoredCompletion(body,{...options,completionId:row.pin??undefined})
      : await client.createStoredCompletion(body, options);
    assert.equal(result.id,row.id);
    if(result.finish_reason==='tool_calls'){
      assert.equal(result.message.tool_calls.length,1);
      const [tool] = result.message.tool_calls;
      assert.deepEqual(tool.function,{name:'read_release_record',arguments:'{}'});
      outcome=tool.id;
    } else {
      assert.equal(result.finish_reason,'stop');
      outcome=result.message.content;
    }
  } catch(error) {
    if (error instanceof ProtocolError) outcome='invalid';
    else if (error.status===409 && error.code==='stored_write_outcome_unknown') outcome='unknown';
    else throw error;
  }
  assert.deepEqual(body,row.original);
  rows.push({name:row.name,sent,outcome});
}
console.log(JSON.stringify(rows));

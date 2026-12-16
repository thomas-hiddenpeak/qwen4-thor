import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {resolve} from 'node:path';
import {pathToFileURL} from 'node:url';
const [client, dir, label] = process.argv.slice(2);
const { ChatClient, ProtocolError } = await import(pathToFileURL(resolve(client,'tools/examples/js/chat_client.mjs')));
const { default: OpenAI } = await import(pathToFileURL(resolve(dir,'index.mjs')));
assert.equal('node-'+JSON.parse(readFileSync(resolve(dir,'package.json'))).version,label);
const observed = [];
for (const row of JSON.parse(readFileSync(0,'utf8'))) {
  const calls = [];
  const api = new ChatClient(OpenAI,{baseURL:'https://q4t.invalid/v1',apiKey:'fixture',
    fetchImpl:async (url,opts) => {
      assert.equal(String(url),'https://q4t.invalid/v1/chat/completions/'+row.id);
      assert.equal(opts.method,'GET');
      assert.equal(opts.body == null,true);
      assert.equal(new Headers(opts.headers).get('authorization'),'Bearer fixture');
      calls.push(opts.method);
      return new Response(row.raw,{status:row.status,headers:{'Content-Type':'application/json'}});
    }});
  let outcome;
  try {
    outcome = (await api.storedCompletion(row.id,row.contract)).message.content;
  } catch (error) {
    if (error instanceof SyntaxError && row.label.endsWith('-truncated')) {
      assert.equal(error.capture?.[0].raw.toString(), row.raw);
      outcome='invalid';
    } else if (error instanceof ProtocolError) outcome='invalid';
    else if (error.status===404) outcome='missing';
    else throw error;
  }
  observed.push({name:row.label,calls,outcome});
}
console.log(JSON.stringify(observed));

import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {resolve} from 'node:path';
import {pathToFileURL} from 'node:url';
const {ChatClient, ProtocolError} = await import(pathToFileURL(resolve(process.argv[2], 'tools/examples/js/chat_client.mjs')));
const {default: OpenAI} = await import(pathToFileURL(resolve(process.argv[3], 'index.mjs')));
const version = JSON.parse(readFileSync(resolve(process.argv[3], 'package.json'))).version;
const result = {};
for (const [name, item] of Object.entries(JSON.parse(readFileSync(0,'utf8')))) {
  const calls = [];
  const client = new ChatClient(OpenAI, {baseURL:'https://q4t.invalid/v1', apiKey:'fixture',
    fetchImpl:async (url, init) => {
      const u = new URL(url), i = calls.length;
      assert.equal(init.method, 'GET');
      assert.equal(u.origin, 'https://q4t.invalid');
      assert.equal(u.pathname, '/v1/chat/completions/' + item.id + (i ? '/messages' : ''));
      calls.push([...u.searchParams].sort());
      if (!i && item.swap) item.request.messages = item.outcome === 'ok' ? [] : item.original;
      return new Response(item.wire[i],{headers:{'content-type':'application/json','x-q4t-chat-history':item.tag}});
    }});
  let outcome;
  try {
    const turn = await client.storedTurn(item.id,item.request,{pageSize:item.size});
    assert.deepEqual(turn.messages,item.original);
    assert.equal(turn.historyId,item.tag);
    assert.equal(turn.completion.message.content,item.answer);
    outcome = 'ok';
  } catch (e) {
    if (!(e instanceof ProtocolError)) throw e;
    outcome = e.message;
  }
  result[name] = {calls,outcome};
}
console.log(JSON.stringify({['node-'+version]:result}));

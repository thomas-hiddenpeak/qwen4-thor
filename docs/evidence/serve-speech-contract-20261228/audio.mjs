/** Use the installed Node SDK parser with an in-memory, same-ID GET. */
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { pathToFileURL } from 'node:url';

const [root, pkg] = process.argv.slice(2);
const { default: OpenAI } = await import(pathToFileURL(resolve(pkg, 'index.mjs')));
const { version } = JSON.parse(readFileSync(resolve(pkg, 'package.json')));
const reader = await import(pathToFileURL(resolve(root, 'tools/serve_responses/stream_client.mjs')));
const results = {};
for (const [name,row] of Object.entries(JSON.parse(readFileSync(0,'utf8')))) {
  const {id,after,body,beta} = row;
  const cursor = new reader.ResponseStreamCursor(id,after);
  const sent = [];
  const sdk = new OpenAI({ baseURL:'https://q4t.invalid/v1', apiKey:'fixture', maxRetries:0,
    fetch:async (url,init) => {
      const u = new URL(url);
      assert.equal(u.origin,'https://q4t.invalid');
      assert.equal(init.method,'GET');
      assert.equal(u.pathname,'/v1/responses/'+id);
      assert.ok(sent.length < 2);
      sent.push([...u.searchParams].sort());
      const raw = sent.length === 2 ? row.lookup : row.wire;
      return new Response(raw,{headers:{'content-type':u.searchParams.get('stream') === 'true'
        ? 'text/event-stream' : 'application/json'}});
    }});
  const query = beta ? {beta:'true'} : {};
  const retrieveStored = key => sdk.responses.retrieve(key,query);
  let outcome;
  try {
    let reply;
    if (row.stream) {
      const window = after === null ? {} : {starting_after:after};
      const events = await sdk.responses.retrieve(id,{...query,...window,stream:true});
      reply = await reader.readResponseTerminal(events,{cursor,request:body,retrieveStored});
    } else {
      reply = reader.readResponseResource(await retrieveStored(id),{request:body});
    }
    assert.equal(reply.id,id);
    assert.equal(reply.status,row.status);
    if (row.digest) assert.equal(reply.q4t_audio.sha256,row.digest);
    outcome = reply.status;
  } catch (e) {
    assert.ok(e instanceof reader.ResponseStreamProtocolError,name+' '+e);
    assert.equal(e.response_id,id);
    outcome = 'rejected';
  }
  results[name] = [sent,outcome,cursor.sequence_number,cursor.terminal];
}
console.log(JSON.stringify({tag:'node-'+version,node:results}));

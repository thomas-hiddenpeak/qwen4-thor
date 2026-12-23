// Capture one SDK operation at most. No outbound network.
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {resolve} from 'node:path';
import {pathToFileURL} from 'node:url';

const [root,pkg] = process.argv.slice(2);
const {default:OpenAI} = await import(pathToFileURL(resolve(pkg,'index.mjs')));
const {version} = JSON.parse(readFileSync(resolve(pkg,'package.json')));
const api = await import(pathToFileURL(resolve(root,'tools/serve_responses/stream_client.mjs')));
const node = {};
for (const [name,original] of Object.entries(JSON.parse(readFileSync(0,'utf8')))) {
  for (const beta of [false,true]) {
    const row = structuredClone(original), sent = [];
    const {body,method:mode,rid} = row;
    const lookup = mode.startsWith('key') || mode.startsWith('unknown');
    const options = {beta,toolHistory:row.history, promptVersion:row.template ?? undefined};
    if (rid) options.responseId = rid;
    let call = api.retrieveStoredResponse, cursor;
    if (lookup) {
      call = api.recoverStoredResponse;
      Object.assign(options,{key:'original-program',capabilities:row.capabilities});
    } else if (mode === 'cancel') {
      call = api.cancelBackgroundResponse;
    } else if (mode === 'resume') {
      call = api.resumeStoredResponse;
      delete options.responseId;
      options.cursor = cursor = new api.ResponseStreamCursor(rid,1);
    }
    const client = new OpenAI({apiKey:'fixture',baseURL:'https://q4t.invalid/v1',maxRetries:2,
      fetch:async (url,config) => {
        const u = new URL(url), headers = new Headers(config.headers);
        assert.equal(u.origin,'https://q4t.invalid');
        assert.equal(sent.length,0);
        if (lookup) {
          assert.equal(config.method,'POST');
          assert.equal(headers.get('idempotency-key'),'original-program');
          assert.deepEqual(JSON.parse(config.body),{...body,q4t_replay_only:true});
        } else if (mode === 'cancel') {
          assert.equal(config.method,'POST');
          assert.ok(!config.body || config.body === '{}');
        } else {
          assert.equal(config.method,'GET');
          assert.ok(!config.body);
        }
        sent.push([config.method,u.pathname+u.search]);
        if (typeof row.reply === 'string') return new Response(row.reply,{headers:{'content-type':'text/event-stream'}});
        return Response.json(row.reply);
      }});
    let outcome;
    try {
      const reply = await call(client,body,options);
      assert.equal(reply.status,'completed');
      assert.equal(reply.output[0].name,'read_release');
      outcome = ['ok',reply.id];
    } catch(error) {
      if (!(error instanceof api.ResponseStreamProtocolError)) throw error;
      outcome = [error.message,error.response_id ?? null];
    }
    assert.deepEqual(row,original);
    node[Number(beta)+'/'+name] = [outcome,sent,cursor ? [cursor.sequence_number,cursor.terminal] : null];
  }
}
console.log(JSON.stringify({version,node}));

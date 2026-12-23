// A Fetch adapter records the full request target and bounds every operation.
import assert from 'node:assert/strict';
import {randomBytes} from 'node:crypto';
import {readFileSync} from 'node:fs';
import {resolve} from 'node:path';
import {pathToFileURL} from 'node:url';

const [root,pkg] = process.argv.slice(2);
const {default:OpenAI} = await import(pathToFileURL(resolve(pkg,'index.mjs')));
const {version} = JSON.parse(readFileSync(resolve(pkg,'package.json')));
const src = file => import(pathToFileURL(resolve(root,'tools/serve_responses/'+file)));
const api = await src('stream_client.mjs');
const tools = await src('tool_input_recovery.mjs');
const node = {};
for (const [name,original] of Object.entries(JSON.parse(readFileSync(0,'utf8')))) {
  for (const beta of [false,true]) {
    const row = structuredClone(original), sent = [];
    const {body,mode,source} = row, parent = source.resource;
    const results = new Map(Object.entries(source.results));
    const opts = {request:source.request,responseId:parent.id,before:row.before,toolHistory:source.history,
      parentPromptVersion:source.version,submissionTargets:row.proof,beta,limit:row.limit,maxPages:row.budget};
    const cursor = new api.ResponseStreamCursor();
    const auth = {key:randomBytes(32),scope:'program'};
    let checkpoint;
    if (mode === 'resume') {
      const bindings = await tools.toolFollowupBindings(parent,results,body,opts);
      await assert.rejects(api.readResponseTerminal(row.prefix,{request:body,cursor,...bindings}),/before a terminal/);
      assert.equal(cursor.sequence_number,row.after);
      assert.equal(cursor.terminal,false);
      checkpoint = cursor.checkpoint(auth);
      Object.assign(opts,{checkpoint,checkpointKey:auth.key,checkpointScope:auth.scope});
    }
    if (mode === 'key') Object.assign(opts,{key:row.key,capabilities:row.capabilities});
    else opts.followupId = row.rid;
    const client = new OpenAI({apiKey:'fixture',baseURL:'https://q4t.invalid/v1',maxRetries:2,
      fetch:async (url,config) => {
        const u = new URL(url), headers = new Headers(config.headers);
        assert.equal(u.origin,'https://q4t.invalid');
        assert.ok(sent.length < row.calls);
        if (mode === 'key' && !sent.length) {
          assert.equal(config.method,'POST');
          assert.equal(headers.get('idempotency-key'),row.key);
          assert.deepEqual(JSON.parse(config.body),{...body,q4t_replay_only:true});
        } else {
          assert.equal(config.method,'GET');
          assert.ok(!config.body && !headers.has('idempotency-key'));
        }
        const payload = sent.length ? row.pages[sent.length-1] : row.reply;
        sent.push([config.method,u.pathname+u.search]);
        if (typeof payload === 'string') return new Response(payload,{headers:{'content-type':'text/event-stream'}});
        return Response.json(payload);
      }});
    const call = {get:tools.readToolFollowup,key:tools.recoverToolFollowup,resume:tools.resumeToolFollowup}[mode];
    let outcome;
    try {
      const reply = await call(client,parent,results,body,opts);
      assert.equal(reply.id,row.rid);
      assert.equal(reply.status,'completed');
      outcome = reply.output[0].name;
    } catch(error) {
      if (!(error instanceof api.ResponseStreamProtocolError)) throw error;
      outcome = error.message;
    }
    assert.deepEqual(row,original);
    if (mode === 'resume') assert.equal(cursor.checkpoint(auth),checkpoint);
    node[Number(beta)+'/'+name] = [outcome,sent];
  }
}
console.log(JSON.stringify({version,node}));

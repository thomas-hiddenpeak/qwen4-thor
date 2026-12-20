import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {resolve} from 'node:path';
import {pathToFileURL} from 'node:url';

const [source, sdk, fixture] = process.argv.slice(2);
const {ChatClient, makeRequest} = await import(pathToFileURL(resolve(source,'chat_client.mjs')));
const capabilities = JSON.parse(JSON.parse(readFileSync(fixture,'utf8')).raw);
capabilities.application_state = {stored_chat_creation_receipt:{
  header:'Idempotency-Key', requires_store:true, claim_before_preparation:true,
  lookup_field:'q4t_replay_only', lookup_value:true, retention_seconds:86400,
  replay:'stored_completion', stream:'reconstructed_deltas', missing_receipt:'stored_write_outcome_unknown',
}};
const out = {};
for (const tag of ['node-6.34.0','node-7.47.0']) {
  const dir = JSON.parse(readFileSync(sdk,'utf8'))[tag];
  const {default:OpenAI} = await import(pathToFileURL(resolve(dir,'index.mjs')));
  const {version} = JSON.parse(readFileSync(resolve(dir,'package.json')));
  assert.equal(tag,'node-'+version);
  const rows = out[tag] = {};
  for (const [mode,value] of [['key','idempotency-key: global'],['count','X-Stainless-Retry-Count: 7'],
    ['clean','X-Project: fixture']]) {
    process.env.OPENAI_CUSTOM_HEADERS = value;
    for (const action of ['chat','createStoredCompletion','recoverStoredCompletion']) {
      for (const stream of [true,false]) {
        const sent = rows[mode+'/'+action+'/'+stream] = [];
        const api = new ChatClient(OpenAI, {baseURL:'https://fixture.invalid/gateway/v1',apiKey:'fixture',
          fetchImpl:async (url,init) => {
            assert.equal(String(url),'https://fixture.invalid/gateway/v1/chat/completions');
            assert.equal(init.redirect,'error');
            const h = new Headers(init.headers), body = JSON.parse(init.body);
            sent.push([h.get('idempotency-key'),h.get('x-stainless-retry-count'),body.q4t_replay_only ?? null,body.stream]);
            return Response.json({error:{message:'fixture'}},{status:404});
          }});
        const request = {...makeRequest([{role:'user',content:'q'}],{stream}),store:true};
        const options = action==='chat' ? {} : {key:'chosen',capabilities};
        await assert.rejects(api[action](request,options), err =>
          sent.length===1 ? err.status===404 : /operation headers/.test(err.message));
        assert.equal(process.env.OPENAI_CUSTOM_HEADERS,value);
      }
    }
  }
}
console.log(JSON.stringify(out));

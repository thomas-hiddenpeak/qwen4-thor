import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {resolve} from 'node:path';
import {pathToFileURL} from 'node:url';
const [root, , pkg] = process.argv.slice(2);
const {default: OpenAI} = await import(pathToFileURL(resolve(pkg, 'index.mjs')));
const {version} = JSON.parse(readFileSync(resolve(pkg, 'package.json')));
const {singleWriteClient} = await import(pathToFileURL(resolve(root, 'tools/serve_responses/write_client.mjs')));
const text = {input:'42', model:'q4t'};
const file = new File(['fixture'], 'fixture.wav', {type:'audio/wav'});
const decision = {...text, questions:[{type:'predicate',name:'check',instructions:'True?'}]};
const calls = {
  speech: c => c.audio.speech.create({...text,voice:'alloy'}),
  transcriptions: c => c.audio.transcriptions.create({model:'q4t',file}),
  translations: c => c.audio.translations.create({model:'q4t',file}),
  batch: c => c.batches.cancel('batch_a'),
  chatkit: c => c.beta.chatkit.sessions.cancel('session_a'),
  completions: c => c.completions.create({prompt:'42',model:'q4t'}),
  decisions: c => c.decisions.create(decision),
  embeddings: c => c.embeddings.create(text),
  evals: c => c.evals.runs.cancel('run_a',{eval_id:'eval_a'}),
  moderations: c => c.moderations.create(text),
  compact: c => c.responses.compact(text),
  count: c => c.responses.inputTokens.count(text),
  thread: c => c.beta.threads.runs.cancel('run_a',{thread_id:'thread_a'}),
  cancel: c => c.uploads.cancel('upload_a'),
  complete: c => c.uploads.complete('upload_a',{part_ids:['part_a']}),
  vector: c => c.vectorStores.fileBatches.cancel('batch_a',{vector_store_id:'vs_a'}),
  search: c => c.vectorStores.search('vs_a',{query:'42'}),
};
const generic = version==='6.34.0' ? {
  decisions: c => c.post('/decisions',{body:decision}),
  evals: c => c.post('/evals/eval_a/runs/run_a/cancel'),
} : {};
let fault, action;
const sent = [], results = [];
const dispatcher = {dispatch(opts, hooks) {
  assert.equal(String(opts.origin), 'https://q4t.invalid');
  assert.equal(opts.path, sent[0][1]);
  hooks.onConnect(()=>{});
  if (fault==='lost') {
    hooks.onError(new Error('lost'));
    return true;
  }
  const headers = ['content-type','application/json','location','/v1/other','x-should-retry','true'];
  hooks.onHeaders(fault, headers.map(h => Buffer.from(h)), ()=>{}, '');
  hooks.onData(Buffer.from('{"error":{"code":"offline"}}'));
  hooks.onComplete([]);
  return true;
}};
const client = new OpenAI({apiKey:'fixture',maxRetries:2,baseURL:'https://q4t.invalid/gateway/v1',
  fetchOptions:{dispatcher,redirect:'follow'},fetch:async (url, options) => {
    const u = new URL(url), h = new Headers(options.headers);
    assert.equal(u.origin,'https://q4t.invalid');
    assert.equal(u.hash,'');
    assert.equal(options.dispatcher,dispatcher);
    let payload = null;
    if (['transcriptions','translations'].includes(action)) {
      const upload = options.body.get('file');
      assert.equal(upload.name,'fixture.wav');
      assert.equal(await upload.text(),'fixture');
      assert.equal(options.body.get('model'),'q4t');
      payload = 'multipart';
    } else if (options.body) payload = JSON.parse(options.body);
    sent.push([options.method,u.pathname+u.search,h.get('x-stainless-retry-count'),
      h.get('openai-beta'),h.get('idempotency-key'),payload]);
    assert.equal(sent.length,1);
    return fetch(url,options);
  }});
for (action of Object.keys(calls)) {
  for (fault of [307,503,'lost']) {
    sent.length = 0;
    let outcome;
    try {
      await (generic[action] ?? calls[action])(singleWriteClient(client));
      assert.fail(action);
    } catch (e) {
      if (e instanceof OpenAI.APIConnectionError && fault!==503) {
        outcome = fault===307 ? 'redirect_error':'disconnect';
      } else if (e instanceof OpenAI.APIError && e.status===503 && fault===503) {
        outcome = '503';
      } else throw e;
    }
    assert.equal(sent.length,1);
    assert.equal(client.maxRetries,2);
    assert.equal(client.fetchOptions.redirect,'follow');
    results.push([action,generic[action]?'sdk_post':'resource',fault,outcome,[...sent]]);
  }
}
console.log(JSON.stringify({version,async_:results}));

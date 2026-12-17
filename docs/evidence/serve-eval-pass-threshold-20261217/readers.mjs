import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {loadSdk} from '../../../tools/serve_protocol/sdk.mjs';
import {pathToFileURL} from 'node:url';

const [directory, version, bundle] = process.argv.slice(2);
const {readEvalPage, readEvalResource} = await import(bundle
  ? pathToFileURL(bundle + '/tools/serve_responses/eval_client.mjs')
  : '../../../tools/serve_responses/eval_client.mjs');
const {OpenAI} = loadSdk(directory, version);
const accepted = {};
let requests = 0;
for (const [label, kind, , payload] of JSON.parse(readFileSync(0,'utf-8'))) {
  const page = label.endsWith('-page');
  const item = page ? payload.data[0] : payload;
  const {eval_id,run_id,id} = item;
  const isRun = kind === 'eval.run';
  const path = '/v1/evals/'+eval_id+'/runs'+(isRun ? '' : '/'+run_id+'/output_items')+(page ? '' : '/'+id);
  const api = new OpenAI({apiKey:'fixture',baseURL:'http://offline.invalid/v1',maxRetries:0,
    fetch: async (input,init) => {
      assert.equal(init.method,'GET');
      assert.equal(new URL(input).pathname,path);
      ++requests;
      return Response.json(payload);
    }}).evals.runs;
  const req = isRun ? (page ? api.list(eval_id) : api.retrieve(id,{eval_id}))
                    : (page ? api.outputItems.list(run_id,{eval_id})
                            : api.outputItems.retrieve(id,{eval_id,run_id}));
  try {
    assert.deepEqual(await (page ? readEvalPage : readEvalResource)(kind,req),payload);
    accepted[label] = true;
  } catch(error) {
    if (!(error instanceof TypeError && error.message.startsWith('Invalid Evals response field '))) throw error;
    accepted[label] = false;
  }
}
assert.equal(requests,Object.keys(accepted).length);
console.log(JSON.stringify({version,requests,accepted}));

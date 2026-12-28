/** Continue the same operation through the SDK and its actual stdio store. */
import assert from 'node:assert/strict';
import { existsSync, readFileSync } from 'node:fs';
import { resolve, join } from 'node:path';
import { pathToFileURL } from 'node:url';

const {ResponsesReleaseLookup} = await import(pathToFileURL(resolve('tools/examples/js/response_project_receipt.mjs')));
const dir = process.argv[2];
const {default: OpenAI} = await import(pathToFileURL(join(dir, 'index.mjs')));
const {version} = JSON.parse(readFileSync(join(dir, 'package.json')));
const {settings, directory, caps, call, answer, frames} = JSON.parse(readFileSync(0, 'utf8'));
const sends = [], outcomes = [];
let step;
const client = new OpenAI({apiKey:'sample-credential', baseURL:'https://q4t.invalid/v1',
  fetch: async (uri, init) => {
    const url = new URL(uri), headers = new Headers(init.headers);
    assert.equal(url.origin, 'https://q4t.invalid');
    assert.equal(url.search, settings.beta ? '?beta=true' : '');
    assert.equal(init.redirect, 'error');
    assert.equal(headers.get('x-stainless-retry-count'), '0');
    if (init.method === 'GET') {
      const row = step === 'pending' ? answer : call;
      assert.equal(url.pathname, '/v1/responses/' + row.id);
      sends.push(row === call ? 'call-get' : 'answer-get');
      if (step === 'changed') return Response.json({...call, created_at:call.created_at + 1});
      if (step === 'accept') return Response.json(call);
      return Response.json({...row, status:step === 'regression' ? 'queued' : 'in_progress',
        completed_at:null, usage:null, output:[]});
    }
    assert.equal(step, 'accept');
    assert.equal(init.method, 'POST');
    assert.equal(url.pathname, '/v1/responses');
    const body = JSON.parse(init.body);
    assert.equal(body.metadata.turn, 'answer');
    assert.equal(headers.get('idempotency-key'), call.metadata.job + '-answer');
    assert.equal(body.metadata.job, call.metadata.job);
    assert.equal(body.previous_response_id, call.id);
    assert.equal(body.q4t_replay_only, undefined);
    assert.deepEqual(JSON.parse(body.input[0].output), {publication_revision:798});
    sends.push('answer-create');
    return new Response(frames.map(frame => 'data: ' + JSON.stringify(frame) + '\n\n').join(''),
      {headers:{'content-type':'text/event-stream'}});
  }});
for (step of ['regression','changed','accept','pending']) {
  const job = new ResponsesReleaseLookup(directory, client, settings);
  await assert.rejects(job.resume({capabilities:caps}), error => {
    outcomes.push(error.code ?? error.name);
    return step === 'pending' ? error.name === 'ResponsePending' && error.response_id === answer.id :
      error.code === 'lookup_invalid';
  });
  assert.equal(existsSync(join(directory, 'claim')), step === 'accept' || step === 'pending');
  assert.equal(existsSync(join(directory, 'final')), false);
}
console.log(JSON.stringify({version, sends, outcomes}));

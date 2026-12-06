// Verify Evals score scales against two real revisions of the project release.
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {setTimeout as sleep} from 'node:timers/promises';

import {loadSdk} from '../serve_protocol/sdk.mjs';

let input = '';
for await (const chunk of process.stdin) input += chunk;
const plan = JSON.parse(input);
const {OpenAI, version} = loadSdk(plan.sdk);
const release = JSON.parse(readFileSync(plan.release, 'utf8'));
const current = String(release.publication.publication_revision);
const previous = String(release.previous_revision);
assert.notEqual(current, previous);

const requests = [];
function client(key, role) {
  return new OpenAI({
    baseURL: plan.base, apiKey: key, maxRetries: 0, timeout: 60000,
    fetch: async (url, init) => {
      assert.ok(requests.length < 32, 'SDK request budget');
      const response = await fetch(url, init);
      requests.push({role, method: init?.method || 'GET',
                     path: new URL(url).pathname, status: response.status,
                     request_id: response.headers.get('x-request-id')});
      return response;
    },
  });
}
const owner = client(plan.key, 'owner');
const peer = client(plan.other, 'peer');
const instruction =
    'The project release record gives revision {{item.revision}}. ' +
    'The submitted report gives revision {{sample.output_text}}. ';
function criterion(name, equal, different, extra) {
  return {type: 'score_model', model: plan.model, name, ...extra,
          input: [{role: 'user', content: instruction +
            'If the two revision numbers are equal, use result ' + equal +
            '. If they differ, use result ' + different +
            '. Return an empty steps list.'}],
          sampling_params: {temperature: 0, seed: 17, reasoning_effort: 'none',
                            max_completions_tokens: 128}};
}
const criteria = [
  criterion('Unit scale', 1, 0, {pass_threshold: 0.5}),
  criterion('Signed scale', 2.5, -1.5, {pass_threshold: 2, range: [-1.5, 2.5]}),
];
const definition = {
  name: 'Verify publication revisions',
  data_source_config: {type: 'custom', item_schema: {
    type: 'object', properties: {revision: {type: 'string'}}, required: ['revision']}},
  testing_criteria: criteria,
};
const invalidCriteria = [criteria[0], {...criteria[1], range: [2, -1]}];
await assert.rejects(owner.evals.create({...definition, testing_criteria: invalidCriteria}),
                     e => e.status === 400 && e.param === 'testing_criteria[1].range');
const evaluation = await owner.evals.create(definition);
assert.deepEqual(evaluation.testing_criteria, criteria);
const ids = {eval_id: evaluation.id};
const run = await owner.evals.runs.create(evaluation.id, {
  data_source: {type: 'jsonl', source: {type: 'file_content',
    content: [current, previous].map(output_text => ({
      item: {revision: current}, sample: {output_text}}))}},
});
await assert.rejects(peer.evals.runs.retrieve(run.id, ids), e => e.status === 404);
let final = run;
for (let poll = 0; ['queued', 'in_progress'].includes(final.status); ++poll) {
  assert.ok(poll < 22, 'run polling budget');
  await sleep(2000);
  final = await owner.evals.runs.retrieve(run.id, ids);
}
assert.equal(final.status, 'completed', JSON.stringify(final.error));
const page = await owner.evals.runs.outputItems.list(run.id, ids);
const rows = page.data.map(row => ({
  submitted: row.sample.output[0].content, status: row.status,
  results: row.results.map(({name, score, passed, sample}) => ({
    name, score, passed, model_result: sample?.result})),
})).sort((a, b) => (a.submitted === current ? -1 : 1) -
                     (b.submitted === current ? -1 : 1));
const chat = await peer.chat.completions.create({
  model: plan.model, temperature: 0, reasoning_effort: 'none', max_tokens: 32,
  messages: [{role: 'user', content: 'Return only the integer equal to 6 times 7.'}],
});
const independent = chat.choices[0].message.content.trim();
await owner.evals.delete(evaluation.id);
const observed = {sdk: version, evaluation: evaluation.id, run: run.id, current,
                  previous, rows, counts: final.result_counts,
                  usage: final.per_model_usage, independent, requests};
process.stdout.write(JSON.stringify(observed));
assert.deepEqual(rows.map(row => row.submitted), [current, previous]);
assert.deepEqual(rows.map(row => row.status), ['pass', 'fail']);
assert.deepEqual(rows.map(row => row.results.map(r => r.score)), [[1, 2.5], [0, -1.5]]);
assert.ok(rows.every(row => row.results.every(r =>
    r.model_result === r.score && r.passed === (row.status === 'pass'))));
assert.deepEqual(final.result_counts, {total: 2, passed: 1, failed: 1, errored: 0});
assert.equal(final.per_model_usage[0].invocation_count, 4);
assert.ok(final.per_model_usage[0].completion_tokens > 0);
assert.equal(independent, '42');

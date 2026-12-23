// Resume real model grades and check the same public records after replacement.
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {setTimeout as sleep} from 'node:timers/promises';
import {loadSdk} from '../serve_protocol/sdk.mjs';

let input = '';
for await (const chunk of process.stdin) input += chunk;
const plan = JSON.parse(input);
assert.ok(['primary', 'light', 'prior'].includes(plan.phase));
const {OpenAI, version} = loadSdk(plan.sdk);
const requests = [];
function client(key, role) {
  return new OpenAI({
    baseURL: plan.base, apiKey: key, maxRetries: 0, timeout: 60000,
    fetch: async (url, init) => {
      assert.ok(requests.length < 96, 'SDK request budget');
      const response = await fetch(url, init);
      const id = response.headers.get('x-request-id');
      assert.match(id, /^req-[a-f0-9]{32}$/);
      requests.push({role, method: init?.method || 'GET',
                     path: new URL(url).pathname, status: response.status, id});
      return response;
    },
  });
}
const owner = client(plan.key, 'owner');
const peer = client(plan.other, 'peer');
const record = JSON.parse(readFileSync(plan.release, 'utf8'));
const actual = String(record.publication.publication_revision);
const earlier = String(record.previous_revision);
assert.notEqual(actual, earlier);

function grader(name, match, mismatch, options) {
  return {type: 'score_model', model: plan.model, name, ...options,
          input: [{role: 'user', content:
            'The project release record gives revision {{item.revision}}. ' +
            'The submitted report gives revision {{sample.output_text}}. ' +
            'If the two revision numbers are equal, use result ' + match +
            '. If they differ, use result ' + mismatch + '. Return an empty steps list.'}],
          sampling_params: {temperature: 0, seed: 17, reasoning_effort: 'none',
                            max_completions_tokens: 128}};
}
const criteria = [
  grader('Unit scale', 1, 0, {pass_threshold: 0.5}),
  grader('Signed scale', 2.5, -1.5, {range: [-1.5, 2.5], pass_threshold: 2}),
];
const definition = {name: 'Recover publication grading', testing_criteria: criteria,
  data_source_config: {type: 'custom', item_schema: {type: 'object',
    properties: {revision: {type: 'string'}, index: {type: 'integer'}},
    required: ['revision', 'index']}}};
const invalid = {...definition, testing_criteria: [
  criteria[0], {...criteria[1], range: [2, -1]}]};
let evaluation = plan.previous?.evaluation;
const runs = owner.evals.runs;
async function submit(answers) {
  const created = await runs.create(evaluation, {data_source: {
    type: 'jsonl', source: {type: 'file_content', content: answers.map(
      (output_text, index) => ({item: {revision: actual, index}, sample: {output_text}}))}}});
  return created.id;
}
async function snapshot(id, answers, partial = false) {
  const options = {eval_id: evaluation};
  const deadline = Date.now() + 75000;
  let run;
  do {
    run = await runs.retrieve(id, options);
    if (!['queued', 'in_progress'].includes(run.status)) break;
    if (partial && run.result_counts.total > 0) break;
    await sleep(500);
  } while (Date.now() < deadline);
  if (partial) {
    assert.equal(run.status, 'in_progress');
    assert.ok(run.result_counts.total > 0 && run.result_counts.total < answers.length);
  } else {
    assert.equal(run.status, 'completed', JSON.stringify(run.error));
  }
  const page = await runs.outputItems.list(id, {...options, limit: answers.length + 1});
  const rows = page.data.sort((a, b) => a.datasource_item.index - b.datasource_item.index);
  assert.ok(rows.length > 0 && rows.length <= answers.length && !page.has_more);
  for (const [index, row] of rows.entries()) {
    assert.equal(row.datasource_item.index, index);
    assert.equal(row.sample.output[0].content, answers[index]);
    const matched = answers[index] === actual;
    assert.equal(row.status, matched ? 'pass' : 'fail');
    assert.deepEqual(row.results.map(r => [r.name, r.score, r.passed, r.sample.result]),
      matched ? [['Unit scale', 1, true, 1], ['Signed scale', 2.5, true, 2.5]] :
                [['Unit scale', 0, false, 0], ['Signed scale', -1.5, false, -1.5]]);
  }
  assert.equal(new Set(rows.map(row => row.id)).size, rows.length);
  if (!partial) {
    const passed = answers.filter(answer => answer === actual).length;
    assert.deepEqual(run.result_counts, {total: answers.length, passed,
      failed: answers.length - passed, errored: 0});
    assert.equal(rows.length, answers.length);
    assert.equal(run.per_model_usage[0].invocation_count, 2 * answers.length);
  }
  return {id, rows, counts: run.result_counts, status: run.status, usage: run.per_model_usage};
}
let invalidStatus;
if (plan.phase === 'prior') {
  // Record the actual predecessor's admission behavior for a NEW definition.
  try {
    const admitted = await owner.evals.create(invalid);
    invalidStatus = 201;
    await owner.evals.delete(admitted.id);
  } catch (err) {
    assert.equal(err.status, 400);
    assert.equal(err.param, 'testing_criteria[1].range');
    invalidStatus = err.status;
  }
} else {
  await assert.rejects(owner.evals.create(invalid), err =>
    err.status === 400 && err.param === 'testing_criteria[1].range');
  invalidStatus = 400;
}
const answers = [actual, earlier, actual, earlier];
if (plan.phase === 'primary') evaluation = (await owner.evals.create(definition)).id;
const fetched = await owner.evals.retrieve(evaluation);
assert.deepEqual(fetched.testing_criteria, criteria);
const id = plan.previous?.shared.id ?? await submit(answers);
await assert.rejects(peer.evals.runs.retrieve(id, {eval_id: evaluation}), err => err.status === 404);
const shared = await snapshot(id, answers, plan.phase === 'primary');
let created, preserved, independent;
if (plan.previous) {
  const old = plan.previous.shared;
  assert.deepEqual(shared.rows.slice(0, old.rows.length), old.rows);
  if (old.status === 'completed') assert.deepEqual(shared, old);
  if (plan.previous.created) {
    preserved = await snapshot(plan.previous.created.id, [earlier]);
    assert.deepEqual(preserved, plan.previous.created);
  }
  const selected = plan.phase === 'light' ? earlier : actual;
  created = await snapshot(await submit([selected]), [selected]);
}
if (plan.phase === 'prior') {
  const chat = await peer.chat.completions.create({model: plan.model, temperature: 0,
    reasoning_effort: 'none', max_tokens: 32, messages: [
      {role: 'user', content: 'Return only the integer equal to 6 times 7.'}]});
  independent = chat.choices[0].message.content.trim();
  assert.equal(independent, '42');
}
assert.equal(new Set(requests.map(r => r.id)).size, requests.length);
process.stdout.write(JSON.stringify({phase: plan.phase, sdk: version, evaluation, shared,
  created, preserved, invalidStatus, independent, requests}));

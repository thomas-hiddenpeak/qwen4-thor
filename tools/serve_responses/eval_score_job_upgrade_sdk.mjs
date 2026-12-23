// Exercise a definition written on rev700 and resume new jobs in both directions.
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {setTimeout as sleep} from 'node:timers/promises';
import {loadSdk} from '../serve_protocol/sdk.mjs';

let stdin = '';
for await (const chunk of process.stdin) stdin += chunk;
const plan = JSON.parse(stdin);
const {OpenAI, version} = loadSdk(plan.sdk);
const release = JSON.parse(readFileSync(plan.release, 'utf8'));
const current = String(release.publication.publication_revision);
const earlier = String(release.previous_revision);
assert.notEqual(current, earlier);
const requests = [];
function client(key, role) {
  return new OpenAI({baseURL: plan.base, apiKey: key, maxRetries: 0, timeout: 60000,
    fetch: async (url, init) => {
      assert.ok(requests.length < 120, 'SDK request budget');
      const res = await fetch(url, init);
      const id = res.headers.get('x-request-id');
      assert.match(id, /^req-[a-f0-9]{32}$/);
      requests.push({role, method: init?.method || 'GET', path: new URL(url).pathname,
                     status: res.status, id});
      return res;
    }});
}
const owner = client(plan.key, 'owner');
const peer = client(plan.other, 'peer');
const runs = owner.evals.runs;
function grader(name, equal, different, limits) {
  return {type: 'score_model', model: plan.model, name, ...limits,
    input: [{role: 'user', content:
      'The project release record gives revision {{item.revision}}. ' +
      'The submitted report gives revision {{sample.output_text}}. ' +
      'If the two revision numbers are equal, use result ' + equal +
      '. If they differ, use result ' + different + '. Return an empty steps list.'}],
    sampling_params: {temperature: 0, seed: 17, reasoning_effort: 'none',
                      max_completions_tokens: 128}};
}
const criteria = [grader('Unit scale', 1, 0, {pass_threshold: 0.5}),
  grader('Signed scale', 2.5, -1.5, {pass_threshold: 2, range: [-1.5, 2.5]})];
const definition = {name: 'Release reports from prior deployments', testing_criteria: criteria,
  data_source_config: {type: 'custom', item_schema: {type: 'object',
    properties: {revision: {type: 'string'}, index: {type: 'integer'}},
    required: ['revision', 'index']}}};
const bad = {...definition, testing_criteria: [criteria[0], {...criteria[1], range: [2, -1]}]};
function rows(answers) {
  return {type: 'jsonl', source: {type: 'file_content', content: answers.map(
    (output_text, index) => ({item: {revision: current, index}, sample: {output_text}}))}};
}
const state = plan.previous?.state || {jobs: {}};
const inputs = {first: [current, earlier, current, earlier],
                second: [earlier, current, earlier], third: [current]};

async function sample(label, partial = false) {
  const answers = inputs[label];
  let saved = state.jobs[label];
  if (!saved) {
    const created = await runs.create(state.valid, {data_source: rows(answers)});
    saved = {id: created.id, items: []};
  }
  const options = {eval_id: state.valid};
  const until = Date.now() + 80000;
  let run;
  do {
    run = await runs.retrieve(saved.id, options);
    if (!['queued', 'in_progress'].includes(run.status)) break;
    if (partial && run.result_counts.total > 0) break;
    await sleep(600);
  } while (Date.now() < until);
  assert.equal(run.status, partial ? 'in_progress' : 'completed', JSON.stringify(run.error));
  const page = await runs.outputItems.list(saved.id, {...options, limit: answers.length + 1});
  const items = page.data.sort((a, b) => a.datasource_item.index - b.datasource_item.index);
  assert.ok(items.length > 0 && !page.has_more);
  assert.deepEqual(items.slice(0, saved.items.length), saved.items);
  assert.equal(new Set(items.map(item => item.id)).size, items.length);
  for (const [i, item] of items.entries()) {
    assert.equal(item.datasource_item.index, i);
    assert.equal(item.sample.output[0].content, answers[i]);
    const match = answers[i] === current;
    assert.deepEqual(item.results.map(r => [r.score, r.passed, r.sample.result]),
      match ? [[1,true,1],[2.5,true,2.5]] : [[0,false,0],[-1.5,false,-1.5]]);
    assert.equal(item.status, match ? 'pass' : 'fail');
  }
  if (partial) {
    assert.ok(items.length < answers.length && run.result_counts.total < answers.length);
  } else {
    const passed = answers.filter(a => a === current).length;
    assert.equal(items.length, answers.length);
    assert.deepEqual(run.result_counts, {total: answers.length, passed, failed: answers.length - passed, errored: 0});
    assert.equal(run.per_model_usage[0].invocation_count, answers.length * 2);
  }
  const result = {id: saved.id, status: run.status, counts: run.result_counts,
                  usage: run.per_model_usage, items};
  if (saved.status === 'completed') assert.deepEqual(result, saved);
  state.jobs[label] = result;
}

let answer;
if (plan.phase === 'seed') {
  state.invalid = (await owner.evals.create(bad)).id;
  assert.equal(requests.at(-1).status, 201);
  state.valid = (await owner.evals.create(definition)).id;
} else {
  const errorAtRange = err => err.status === 400 && err.param === 'testing_criteria[1].range';
  await assert.rejects(owner.evals.create(bad), errorAtRange);
  await assert.rejects(peer.evals.runs.create(state.invalid, {data_source: rows([current])}),
                       err => err.status === 404);
  await assert.rejects(runs.create(state.invalid, {data_source: rows([current])}), errorAtRange);
}
const historical = await owner.evals.retrieve(state.invalid);
const valid = await owner.evals.retrieve(state.valid);
assert.deepEqual(historical.testing_criteria, bad.testing_criteria);
assert.deepEqual(valid.testing_criteria, criteria);
const list = await runs.list(state.invalid);
assert.deepEqual(list.data, []);
assert.ok(!list.has_more);
switch (plan.phase) {
  case 'seed': break;
  case 'primary': await sample('first', true); break;
  case 'retained-light':
    await sample('first');
    await sample('second', true);
    break;
  case 'light':
    await sample('first');
    await sample('second');
    break;
  case 'retained-primary': {
    await sample('first');
    await sample('second');
    await sample('third');
    const chat = await peer.chat.completions.create({model: plan.model, temperature: 0,
      reasoning_effort: 'none', max_tokens: 32, messages: [{role: 'user', content:
        'Return only the integer equal to 6 times 7.'}]});
    answer = chat.choices[0].message.content.trim();
    assert.equal(answer, '42');
    break;
  }
  default: throw Error('unknown phase');
}
assert.equal(new Set(requests.map(r => r.id)).size, requests.length);
process.stdout.write(JSON.stringify({sdk: version, phase: plan.phase, state, requests, answer}));

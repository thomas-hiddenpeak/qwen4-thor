import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {test} from 'node:test';
import {ProjectTitleMismatch, verifiedProjectTitle} from './response_project_title.mjs';

const url = new URL('../../../docs/evidence/serve-followup-structured-20261222/unit.json', import.meta.url);
const original = JSON.parse(readFileSync(url, 'utf8'));

test('checked title leaves the inputs intact', () => {
  const {reply, expected, ...options} = structuredClone(original);
  assert.deepEqual(verifiedProjectTitle(reply, options), expected);
  assert.deepEqual(verifiedProjectTitle(reply, {...options, retrievalInclude: []}), expected);
  assert.deepEqual({reply, expected, ...options}, original);
});

test('title and citation require the original attribution', () => {
  const {reply, expected, ...options} = structuredClone(original);
  const fields = {user: 'x', safety_identifier: 'y', personality: 'friendly'};
  Object.assign(options.submitted, fields);
  Object.assign(reply, fields);
  assert.deepEqual(verifiedProjectTitle(reply, options), expected);
  for (const key of Object.keys(fields)) {
    assert.throws(() => verifiedProjectTitle({...reply, [key]: 'pragmatic'}, options), new RegExp(key));
  }
});

test('require the original approval, target and exact reason', () => {
  const {reply, review, ...options} = structuredClone(original);
  for (const change of [{approve: false}, {approve: 1}, {reason: null}, {reason: ''},
    {extra: null}, {proposal: {...review.proposal, optional: null}}]) {
    assert.throws(() => verifiedProjectTitle(reply, {...options, review: {...review, ...change}}),
      ProjectTitleMismatch);
  }
  review.proposal.arguments = '{"path":"docs/OTHER.md","start_line":1,"line_count":3}';
  assert.throws(() => verifiedProjectTitle(reply, {...options, review}), ProjectTitleMismatch);
});

test('record version, numeric types and nested JSON remain bound', () => {
  const {reply, record, ...options} = structuredClone(original);
  for (const change of [{sha256: '0'.repeat(64)}, {start_line: true}, {truncated: true}]) {
    const copy = {...record, source: {...record.source, ...change}};
    assert.throws(() => verifiedProjectTitle(reply, {...options, record: copy}), ProjectTitleMismatch);
  }
  const [call] = reply.output;
  call.output = '{"isError":true,' + call.output.slice(1);
  assert.throws(() => verifiedProjectTitle(reply, {...options, record}), ProjectTitleMismatch);
});

test('a wrong title is valid JSON but cannot be published', () => {
  const {reply, expected, ...options} = structuredClone(original);
  const message = reply.output.at(-1);
  message.content[0].text = JSON.stringify({...expected, title: 'unrelated'});
  assert.throws(() => verifiedProjectTitle(reply, options), ProjectTitleMismatch);
  message.content = [{type: 'refusal', refusal: 'No data'}];
  assert.equal(verifiedProjectTitle(reply, options), null);
});

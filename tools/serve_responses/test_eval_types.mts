import OpenAI from 'openai';
import {iterEvalPages, readEvalPage, readEvalResource, recoverEvalWrite} from './eval_client.mjs';
import type {EvalDefinition, EvalOutputItem, EvalPage, EvalRun} from './eval_client.mjs';

declare const client: OpenAI;
declare const definitionInput: Parameters<typeof client.evals.create>[0];
declare const runInput: Parameters<typeof client.evals.runs.create>[1];
const lookup = {key: 'operation', capabilities: {}};
const restoredDefinition: EvalDefinition = await recoverEvalWrite(client, '/v1/evals', definitionInput, lookup);
const restoredRun: EvalRun = await recoverEvalWrite(client, '/v1/evals/eval_id/runs', runInput, lookup);
// @ts-expect-error Recovery needs the original key and a reviewed capability.
await recoverEvalWrite(client, '/v1/evals', definitionInput, {capabilities: {}});
// @ts-expect-error Only Evals create, definition update and run creation are supported.
await recoverEvalWrite(client, '/v1/responses', {}, lookup);
const defs = client.evals;
const runs = defs.runs;
const args = {eval_id: 'eval_id'};
const created: EvalDefinition = await readEvalResource('eval', defs.create(definitionInput));
const edited: EvalDefinition = await readEvalResource('eval', defs.update(created.id, {name: 'review'}));
const saved: EvalDefinition = await readEvalResource('eval', defs.retrieve(edited.id));
const queued: EvalRun = await readEvalResource('eval.run', runs.create(saved.id, runInput));
const canceled: EvalRun = await readEvalResource('eval.run', runs.cancel(queued.id, args));
const run: EvalRun = await readEvalResource('eval.run', runs.retrieve(canceled.id, args));
const item: EvalOutputItem = await readEvalResource('eval.run.output_item',
  runs.outputItems.retrieve('outputitem_id', {...args, run_id: run.id}));
const page: EvalPage<EvalRun> = await readEvalPage('eval.run', runs.list(run.eval_id, {limit: 1}));
const definitionPage: EvalPage<EvalDefinition> = await readEvalPage('eval', defs.list({limit: 1}));
await readEvalPage('eval.run', runs.list(run.eval_id, {after: run.id}), {eval_id: run.eval_id, after: run.id});
const list = (after?: string) => runs.outputItems.list(run.id, {...args, after});
iterEvalPages('eval.run.output_item', list, item.id);
iterEvalPages('eval.run.output_item', list, {...args, run_id: run.id, after: item.id});
// @ts-expect-error An explicit output scope requires both parent IDs.
iterEvalPages('eval.run.output_item', list, args);
// @ts-expect-error A run listing has no run_id parent.
await readEvalPage('eval.run', runs.list(run.eval_id), {...args, run_id: run.id});
for await (const outputs of iterEvalPages('eval.run.output_item',
  after => runs.outputItems.list(run.id, {...args, limit: 1, after}))) {
  const sampleError: typeof item.sample.error = outputs.data[0].sample.error;
}

declare const omitted: Omit<EvalRun, 'metadata'>;
// @ts-expect-error The metadata key is required even when it is null.
const missing: EvalRun = omitted;
// @ts-expect-error Metadata values must be strings.
const numeric: EvalDefinition = {...saved, metadata: {revision: 702}};
// @ts-expect-error Each Evals page carries both endpoints.
const missingCursor: EvalPage<EvalRun> = {data: [run], object: 'list', has_more: false, last_id: run.id};
// @ts-expect-error The discriminator selects the response type of the named SDK call.
await readEvalResource('eval.run.output_item', defs.retrieve(saved.id));

const runState: 'queued' | 'in_progress' | 'completed' | 'failed' | 'canceled' = run.status;
const itemState: 'pass' | 'fail' | 'error' = item.status;
// @ts-expect-error An output verdict is not a run state.
const verdictAsState: EvalRun['status'] = 'pass';
// @ts-expect-error An unrecognized status cannot be used as a grade.
const invalidVerdict: EvalOutputItem['status'] = 'other';

import type { EvalRetrieveResponse } from 'openai/resources/evals/evals';
import type { RunRetrieveResponse } from 'openai/resources/evals/runs/runs';
import type { OutputItemRetrieveResponse } from 'openai/resources/evals/runs/output-items';
import type { EvalDefinition, EvalRun, EvalOutputItem, EvalPage } from './eval_client.js';

export type { EvalDefinition, EvalRun, EvalOutputItem, EvalPage } from './eval_client.js';

interface Resources {
  'eval': EvalDefinition;
  'eval.run': EvalRun;
  'eval.run.output_item': EvalOutputItem;
}

interface SdkResources {
  'eval': EvalRetrieveResponse;
  'eval.run': RunRetrieveResponse;
  'eval.run.output_item': OutputItemRetrieveResponse;
}

type SdkRequest<T> = PromiseLike<T> & { asResponse(): Promise<Response> };
type ListRequest<K extends keyof Resources> = SdkRequest<{ data: SdkResources[K][] }>;

interface PageScope {
  'eval': { after?: string };
  'eval.run': { eval_id: string; after?: string };
  'eval.run.output_item': { eval_id: string; run_id: string; after?: string };
}

export function readEvalResource<K extends keyof Resources>(
  kind: K, request: SdkRequest<SdkResources[K]>
): Promise<Resources[K]>;

export function readEvalPage<K extends keyof Resources>(
  kind: K, request: ListRequest<K>, start?: string | PageScope[K]
): Promise<EvalPage<Resources[K]>>;

export function iterEvalPages<K extends keyof Resources>(
  kind: K, list: (after?: string) => ListRequest<K>, start?: string | PageScope[K]
): AsyncGenerator<EvalPage<Resources[K]>>;

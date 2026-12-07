import type { EvalRetrieveResponse } from 'openai/resources/evals/evals';
import type { RunRetrieveResponse } from 'openai/resources/evals/runs/runs';
import type { OutputItemRetrieveResponse } from 'openai/resources/evals/runs/output-items';

type NullableFields<T, K extends keyof T> = Omit<T, K> & {
  [P in K]: T[P] | null;
};

type WithMetadata<T> = Omit<T, 'metadata'> & { metadata: Record<string, string> | null };

export type EvalDefinition = WithMetadata<EvalRetrieveResponse>;

export type EvalRun = NullableFields<
  WithMetadata<RunRetrieveResponse>,
  'error' | 'model' | 'name' | 'per_model_usage' | 'per_testing_criteria_results'
>;

export type EvalOutputItem = Omit<OutputItemRetrieveResponse, 'sample'> & {
  sample: NullableFields<OutputItemRetrieveResponse['sample'], 'error'>;
};

export interface EvalPage<Item> {
  object: 'list';
  data: Item[];
  first_id: string;
  last_id: string;
  has_more: boolean;
}

import type { RunRetrieveResponse } from 'openai/resources/evals/runs/runs';
import type { OutputItemRetrieveResponse } from 'openai/resources/evals/runs/output-items';

type NullableFields<T, K extends keyof T> = Omit<T, K> & {
  [P in K]: T[P] | null;
};

export type EvalRun = NullableFields<
  RunRetrieveResponse,
  'error' | 'model' | 'name' | 'per_model_usage' | 'per_testing_criteria_results'
>;

export type EvalOutputItem = Omit<OutputItemRetrieveResponse, 'sample'> & {
  sample: NullableFields<OutputItemRetrieveResponse['sample'], 'error'>;
};

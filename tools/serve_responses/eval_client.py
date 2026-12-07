"""Strict OpenAI Python SDK models for the nullable Evals HTTP fields."""
from openai.types.evals.eval_api_error import EvalAPIError
from openai.types.evals.run_retrieve_response import (
    PerModelUsage,
    PerTestingCriteriaResult,
    RunRetrieveResponse,
)
from openai.types.evals.runs.output_item_retrieve_response import (
    OutputItemRetrieveResponse,
    Sample,
)


class EvalRun(RunRetrieveResponse):
    error: EvalAPIError | None
    model: str | None
    name: str | None
    per_model_usage: list[PerModelUsage] | None
    per_testing_criteria_results: list[PerTestingCriteriaResult] | None


class EvalSample(Sample):
    error: EvalAPIError | None


class EvalOutputItem(OutputItemRetrieveResponse):
    sample: EvalSample

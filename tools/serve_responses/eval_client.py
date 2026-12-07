"""Strict Evals resources and cursor pages for the OpenAI Python SDK."""
from typing import Generic, Literal, TypeVar

import pydantic
from openai import BaseModel
from openai.pagination import AsyncCursorPage, SyncCursorPage
from openai.types.eval_retrieve_response import EvalRetrieveResponse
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


class EvalDefinition(EvalRetrieveResponse):
    metadata: dict[str, pydantic.StrictStr] | None = pydantic.Field(...)


class EvalRun(RunRetrieveResponse):
    metadata: dict[str, pydantic.StrictStr] | None = pydantic.Field(...)
    error: EvalAPIError | None = pydantic.Field(...)
    model: str | None = pydantic.Field(...)
    name: str | None = pydantic.Field(...)
    per_model_usage: list[PerModelUsage] | None = pydantic.Field(...)
    per_testing_criteria_results: list[PerTestingCriteriaResult] | None = pydantic.Field(...)


class EvalSample(Sample):
    error: EvalAPIError | None = pydantic.Field(...)


class EvalOutputItem(OutputItemRetrieveResponse):
    sample: EvalSample


ItemT = TypeVar("ItemT", bound=EvalDefinition | EvalRun | EvalOutputItem)


def _check_cursors(items, first_id, last_id, has_more):
    if items:
        if not first_id or not last_id or (first_id, last_id) != (items[0].id, items[-1].id):
            raise ValueError("Evals page cursors do not match its first and last records")
    elif first_id or last_id or has_more:
        raise ValueError("An empty Evals page cannot have a continuation or record IDs")


class _EvalCursorFields(BaseModel):
    object: Literal["list"]
    first_id: pydantic.StrictStr
    last_id: pydantic.StrictStr
    has_more: pydantic.StrictBool

    if hasattr(pydantic, "model_validator"):
        @pydantic.model_validator(mode="after")
        def _validate_cursors(self):
            _check_cursors(self.data, self.first_id, self.last_id, self.has_more)
            return self
    else:
        @pydantic.root_validator(skip_on_failure=True)
        def _validate_cursors(cls, values):
            _check_cursors(values["data"], values["first_id"], values["last_id"], values["has_more"])
            return values


class EvalPage(_EvalCursorFields, SyncCursorPage[ItemT], Generic[ItemT]):
    """An Evals list response with the SDK's synchronous pagination."""


class AsyncEvalPage(_EvalCursorFields, AsyncCursorPage[ItemT], Generic[ItemT]):
    """An Evals list response with the SDK's asynchronous pagination."""

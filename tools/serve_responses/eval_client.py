"""Strict Evals resources and cursor pages for the OpenAI Python SDK."""
from itertools import islice
from math import isfinite
from threading import Lock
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


def _check_totals(counts, criteria):
    # Keep counters lossless across readers, including JavaScript.
    def counter(value):
        return type(value) is int and 0 <= value <= 2**53 - 1

    if (not all(map(counter, (counts.total, counts.passed, counts.failed, counts.errored)))
            or counts.passed + counts.failed + counts.errored != counts.total):
        raise ValueError("Inconsistent Evals result_counts")
    if criteria is None:
        return
    failed = 0
    for row in criteria:
        # An error may occur after some, but not all, graders have finished.
        if (not counter(row.passed) or not counter(row.failed)
                or row.passed < counts.passed
                or not counts.total - counts.errored <= row.passed + row.failed <= counts.total):
            raise ValueError("Inconsistent Evals per_testing_criteria_results")
        failed += row.failed
    if failed < counts.failed:
        raise ValueError("Evals failed rows lack failed criteria")


class EvalRun(RunRetrieveResponse):
    metadata: dict[str, pydantic.StrictStr] | None = pydantic.Field(...)
    error: EvalAPIError | None = pydantic.Field(...)
    model: str | None = pydantic.Field(...)
    name: str | None = pydantic.Field(...)
    per_model_usage: list[PerModelUsage] | None = pydantic.Field(...)
    per_testing_criteria_results: list[PerTestingCriteriaResult] | None = pydantic.Field(...)

    if hasattr(pydantic, "model_validator"):
        @pydantic.model_validator(mode="after")
        def _validate_totals(self):
            _check_totals(self.result_counts, self.per_testing_criteria_results)
            return self
    else:
        @pydantic.root_validator(skip_on_failure=True)
        def _validate_totals(cls, values):
            _check_totals(values["result_counts"], values["per_testing_criteria_results"])
            return values


class EvalSample(Sample):
    error: EvalAPIError | None = pydantic.Field(...)


def _check_verdict(status, results, sample):
    if any(not isfinite(grade.score) for grade in results):
        raise ValueError("Non-finite Evals score")
    # Decimal thresholds may be indistinguishable after SDK parsing.
    # The server's grade flags are authoritative.
    if status in ("pass", "fail") and (status == "pass") != all(g.passed for g in results):
        raise ValueError("Inconsistent Evals output status")
    if status == "error" and sample.error is None:
        raise ValueError("Missing Evals sample.error")


class EvalOutputItem(OutputItemRetrieveResponse):
    sample: EvalSample

    if hasattr(pydantic, "model_validator"):
        @pydantic.model_validator(mode="after")
        def _validate_verdict(self):
            _check_verdict(self.status, self.results, self.sample)
            return self
    else:
        @pydantic.root_validator(skip_on_failure=True)
        def _validate_verdict(cls, values):
            _check_verdict(values["status"], values["results"], values["sample"])
            return values


ItemT = TypeVar("ItemT", bound=EvalDefinition | EvalRun | EvalOutputItem)
_cursor_lock = Lock()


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
    _cursors: dict[str, None] = pydantic.PrivateAttr(default_factory=dict)
    _cursor_count: int = pydantic.PrivateAttr(default=0)

    def next_page_info(self):
        if not self.has_more:
            return None
        return super().next_page_info()

    def _set_private_attributes(self, *args, **kwargs):
        # The SDK binds the original request here for both raw and subsequent pages.
        super()._set_private_attributes(*args, **kwargs)
        after = (self._options.params or {}).get("after")
        if self.data and self.last_id == after:
            raise ValueError("Evals returned a repeated continuation cursor")
        self._cursors = dict.fromkeys(cursor for cursor in (after, self.last_id)
                                      if isinstance(cursor, str) and cursor)
        self._cursor_count = len(self._cursors)

    def _continue_with(self, page):
        if not page.data:
            return page
        with _cursor_lock:
            cursors = self._cursors
            if len(cursors) > self._cursor_count:
                # An explicit retry from an earlier page starts an independent branch.
                cursors = dict.fromkeys(islice(cursors, self._cursor_count))
            if page.last_id in cursors:
                raise ValueError("Evals returned a repeated continuation cursor")
            cursors[page.last_id] = None
            page._cursors = cursors
            page._cursor_count = len(cursors)
        return page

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

    def get_next_page(self):
        return self._continue_with(super().get_next_page())


class AsyncEvalPage(_EvalCursorFields, AsyncCursorPage[ItemT], Generic[ItemT]):
    """An Evals list response with the SDK's asynchronous pagination."""

    async def get_next_page(self):
        return self._continue_with(await super().get_next_page())

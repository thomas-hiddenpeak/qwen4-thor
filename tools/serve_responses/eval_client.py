"""Strict Evals resources and cursor pages for the OpenAI Python SDK."""
from collections.abc import Mapping
from copy import deepcopy
from functools import partial
from inspect import isawaitable
from itertools import islice
import json
from math import isfinite
import re
from threading import Lock
from typing import Generic, Literal, TypeVar
from urllib.parse import parse_qs, unquote, urlsplit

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


def _counter(value):
    return type(value) is int and 0 <= value <= 2**53 - 1


def _check_run_wire(data):
    # Inspect original JSON before the SDK can convert True or "1" to 1.
    if not isinstance(data, dict):
        return data
    counts = data.get("result_counts")
    if isinstance(counts, dict) and not all(_counter(counts.get(k)) for k in
                                            ("total", "passed", "failed", "errored")):
        raise ValueError("Invalid Evals result_counts")
    criteria = data.get("per_testing_criteria_results")
    if isinstance(criteria, list):
        for row in criteria:
            if isinstance(row, dict) and not all(_counter(row.get(k)) for k in ("passed", "failed")):
                raise ValueError("Invalid Evals per_testing_criteria_results")

    # The server groups sampling, model grading and embeddings by model.
    # It can account a call before the associated result is committed.
    usage = data.get("per_model_usage")
    if usage is None:
        return data
    if not isinstance(usage, list):
        raise ValueError("Invalid Evals per_model_usage")
    seen = set()
    for entry in usage:
        row = entry.to_dict() if isinstance(entry, PerModelUsage) else entry
        if not isinstance(row, dict):
            raise ValueError("Invalid Evals model usage")
        name = row.get("model_name")
        # The Python SDK aliases model_name to run_model_name internally.
        if (not isinstance(name, str) or not name or name in seen
                or "run_model_name" in row and row["run_model_name"] != name):
            raise ValueError("Invalid or duplicate Evals model_name")
        seen.add(name)
        if (not all(_counter(row.get(k)) for k in ("invocation_count", "prompt_tokens",
                    "completion_tokens", "total_tokens", "cached_tokens"))
                or row["invocation_count"] == 0
                or row["total_tokens"] != row["prompt_tokens"] + row["completion_tokens"]
                or row["cached_tokens"] > row["prompt_tokens"]):
            raise ValueError("Inconsistent Evals per_model_usage")
    return data


def _check_totals(counts, criteria):
    if (not all(map(_counter, (counts.total, counts.passed, counts.failed, counts.errored)))
            or counts.passed + counts.failed + counts.errored != counts.total):
        raise ValueError("Inconsistent Evals result_counts")
    if criteria is None:
        return
    failed = 0
    for row in criteria:
        # An error may occur after some, but not all, graders have finished.
        if (not _counter(row.passed) or not _counter(row.failed)
                or row.passed < counts.passed
                or not counts.total - counts.errored <= row.passed + row.failed <= counts.total):
            raise ValueError("Inconsistent Evals per_testing_criteria_results")
        failed += row.failed
    if failed < counts.failed:
        raise ValueError("Evals failed rows lack failed criteria")


class EvalRun(RunRetrieveResponse):
    status: Literal["queued", "in_progress", "completed", "failed", "canceled"]
    metadata: dict[str, pydantic.StrictStr] | None = pydantic.Field(...)
    error: EvalAPIError | None = pydantic.Field(...)
    model: str | None = pydantic.Field(...)
    name: str | None = pydantic.Field(...)
    per_model_usage: list[PerModelUsage] | None = pydantic.Field(...)
    per_testing_criteria_results: list[PerTestingCriteriaResult] | None = pydantic.Field(...)

    if hasattr(pydantic, "model_validator"):
        @pydantic.model_validator(mode="before")
        @classmethod
        def _validate_wire(cls, data):
            return _check_run_wire(data)

        @pydantic.model_validator(mode="after")
        def _validate_totals(self):
            _check_totals(self.result_counts, self.per_testing_criteria_results)
            return self
    else:
        @pydantic.root_validator(pre=True)
        def _validate_wire(cls, values):
            return _check_run_wire(values)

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


def _check_grade_wire(data):
    # A truthy string or numeric flag must not turn into a passing grade.
    results = data.get("results") if isinstance(data, dict) else None
    if isinstance(results, list):
        for grade in results:
            if isinstance(grade, dict) and (type(grade.get("passed")) is not bool
                                            or type(grade.get("score")) not in (int, float)):
                raise ValueError("Invalid Evals grade")
    return data


class EvalOutputItem(OutputItemRetrieveResponse):
    status: Literal["pass", "fail", "error"]
    sample: EvalSample

    if hasattr(pydantic, "model_validator"):
        @pydantic.model_validator(mode="before")
        @classmethod
        def _validate_grade(cls, data):
            return _check_grade_wire(data)

        @pydantic.model_validator(mode="after")
        def _validate_verdict(self):
            _check_verdict(self.status, self.results, self.sample)
            return self
    else:
        @pydantic.root_validator(pre=True)
        def _validate_grade(cls, values):
            return _check_grade_wire(values)

        @pydantic.root_validator(skip_on_failure=True)
        def _validate_verdict(cls, values):
            _check_verdict(values["status"], values["results"], values["sample"])
            return values


def _lookup(target, request, key, capabilities):
    match = (isinstance(target, str) and
             re.fullmatch(r"/v1/evals(?:/(eval_[a-zA-Z0-9_-]{1,123})(/runs)?)?", target))
    if (not match or not isinstance(request, dict) or "q4t_replay_only" in request
            or not isinstance(key, str) or not re.fullmatch(r"[!-+\--~]{1,255}", key)):
        raise ValueError("Invalid Evals write lookup")
    parent, runs = match.groups()
    route = "/v1/evals" + ("/{eval_id}" if parent else "") + (runs or "")
    service = capabilities.get("evals") if isinstance(capabilities, dict) else None
    info = service.get("write_receipts") if isinstance(service, dict) else None
    if (not isinstance(info, dict) or info.get("header") != "Idempotency-Key"
            or info.get("lookup_field") != "q4t_replay_only" or info.get("lookup_value") is not True
            or info.get("match") != "same_client_key_target_and_body"
            or info.get("replay") != "current_resource"
            or info.get("missing_receipt") != "stored_write_outcome_unknown"
            or not isinstance(info.get("post_paths"), list) or route not in info["post_paths"]):
        raise ValueError("Evals write lookup is unavailable")
    # Use the SDK's JSON transport directly. Named create methods can drop
    # extensions or translate fields before constructing their request body.
    headers = {"Idempotency-Key": key, "X-Stainless-Raw-Response": "true"}
    options = dict(cast_to=object, body=dict(deepcopy(request), q4t_replay_only=True),
                   options={"headers": headers, "follow_redirects": False})
    return options, parent, runs is not None


def _recovered(value, parent, run):
    model = EvalRun if run else EvalDefinition
    result = (model.model_validate(value, strict=True) if hasattr(pydantic, "model_validator")
              else model.parse_obj(value))
    if run:
        if not re.fullmatch(r"evalrun_[a-zA-Z0-9_-]{1,120}", result.id) or result.eval_id != parent:
            raise ValueError("Wrong Evals run receipt")
    elif not re.fullmatch(r"eval_[a-zA-Z0-9_-]{1,123}", result.id) or (parent and result.id != parent):
        raise ValueError("Wrong Evals definition receipt")
    return result


def _guard_operation_headers(client):
    """Guard a private SDK copy, including changes during async credential resolution."""
    def reject_defaults():
        for headers in (getattr(client, '_custom_headers', None),
                        getattr(client, '_q4t_adapter_headers', None),
                        getattr(getattr(client, '_client', None), 'headers', None)):
            if hasattr(type(headers), 'keys') and any(
                    k.lower() in ('idempotency-key', 'x-stainless-retry-count',
                                  b'idempotency-key', b'x-stainless-retry-count') for k in headers.keys()):
                raise ValueError('Remove default operation headers before writing')

    reject_defaults()
    build = getattr(client, '_build_request', None)
    if callable(build):
        def checked(options, *args, **kwargs):
            request = build(options, *args, **kwargs)
            reject_defaults()
            # Compare the assembled wire with this operation, never a global key.
            headers = getattr(options, 'headers', None) or {}
            keys = [v.decode('ascii') if isinstance(v, bytes) else v for k, v in headers.items()
                    if k.lower() in ('idempotency-key', b'idempotency-key')]
            if (len(keys) > 1 or request.headers.get_list('idempotency-key') != keys
                    or request.headers.get_list('x-stainless-retry-count') != ['0']):
                raise ValueError('Unexpected SDK operation headers')
            return request

        client._build_request = checked
    return client


# The SDK can share an HTTP client across requests. Its default parameters
# may change and revert inside build_request. Compare the assembled query
# against the operation itself, keeping repeated values in their original order.
def _operation_query(client, options):
    query = urlsplit(str(getattr(options, 'url', ''))).query
    params = getattr(options, 'params', None)
    if not params:
        # A receipt can bind the exact spelling of the embedded query.
        return query
    from openai import Omit
    fields = {k: v for k, v in params.items() if not isinstance(v, Omit)}
    expected = parse_qs(query, keep_blank_values=True)
    expected.update(parse_qs(client.qs.stringify(fields), keep_blank_values=True))
    return expected


def _transport_headers(client):
    headers = getattr(getattr(client, '_client', None), 'headers', None)
    raw = getattr(headers, 'raw', None)
    return tuple(raw) if isinstance(raw, (list, tuple)) else None


def _pin_operation_defaults(client, scoped):
    # Independently packaged readers cannot import the write helper. Preserve
    # absent defaults too: SDK constructors can read the environment again.
    for name in ('project', 'organization'):
        if hasattr(client, name):
            setattr(scoped, name, getattr(client, name))
    headers = getattr(client, '_custom_headers', None)
    copied = getattr(scoped, '_custom_headers', None)
    if hasattr(type(headers), 'keys'):
        # Reject selectors introduced while copying before restoring the
        # original headers. Existing defaults still use the operation guards.
        if hasattr(type(copied), 'keys'):
            for key in copied.keys():
                if key in headers:
                    continue
                if key.lower() in ('idempotency-key', 'x-stainless-retry-count',
                                    b'idempotency-key', b'x-stainless-retry-count'):
                    raise ValueError('Remove default operation headers before writing')
                if key.lower() in ('openai-beta', b'openai-beta'):
                    raise ValueError('Unexpected OpenAI-Beta on SDK copy')
        scoped._custom_headers = dict(headers)
    elif hasattr(type(copied), 'keys'):
        # A wrapper may expose SDK defaults only on its request copy. Take
        # the first visible snapshot, but keep checking the original mapping
        # for operation controls added during credential resolution.
        scoped._custom_headers = dict(copied)
        scoped._q4t_adapter_headers = copied
    prior = getattr(client, '_q4t_operation_headers', None)
    scoped._q4t_operation_headers = prior if isinstance(prior, tuple) else _transport_headers(scoped)


def _receipt_client(client):
    lookup = client.with_options(max_retries=0)
    if lookup is client:
        raise ValueError('Expected a private Evals request client')
    _pin_operation_defaults(client, lookup)

    def check_defaults():
        if _transport_headers(lookup) != lookup._q4t_operation_headers:
            raise ValueError('Shared HTTP headers changed during Evals lookup')
        if ("?" in str(lookup.base_url) or "#" in str(lookup.base_url)
                or lookup.default_query or getattr(lookup._client, "params", None)):
            raise ValueError("Unexpected SDK query on Evals lookup")

    check_defaults()
    # Keep explicit page selectors, but reject shared defaults added
    # while credentials were being resolved on the private SDK copy.
    build = getattr(lookup, "_build_request", None)
    if callable(build):
        def checked(*args, **kwargs):
            check_defaults()
            expected = _operation_query(lookup, args[0] if args else kwargs.get('options'))
            request = build(*args, **kwargs)
            check_defaults()
            query = urlsplit(str(request.url)).query
            actual = query if isinstance(expected, str) else parse_qs(query, keep_blank_values=True)
            if actual != expected:
                raise ValueError('Unexpected SDK query on Evals lookup')
            return request

        lookup._build_request = checked
    # A workload identity has an independent allowance for a second POST
    # after a 401. Consume only that allowance on the disposable SDK copy.
    if getattr(lookup, "_workload_identity_auth", None) is not None:
        send = getattr(lookup, "_send_with_auth_retry", None)
        if not callable(send):
            raise ValueError("Cannot disable SDK authentication replay")
        lookup._send_with_auth_retry = partial(send, retried=True)
    return lookup


def _read_json(raw, *, page=False):
    wire = raw.http_response
    h = wire.headers
    media = h.get("content-type", "")
    length, transfer = h.get("content-length"), h.get("transfer-encoding")
    coding = [v.strip().lower() for v in h.get("content-encoding", "identity").split(",")]
    if (wire.status_code != 200 or "content-range" in h or "," in media
            or media.partition(";")[0].strip().lower() != "application/json"
            or (transfer is not None and (length is not None or transfer.strip().lower() != "chunked"))
            or any(v not in ("gzip", "x-gzip", "br", "deflate", "zstd", "identity") for v in coding)):
        raise ValueError("Invalid Evals response headers")
    if length is not None:
        token = length.strip(" \t")
        if (not re.fullmatch("[0-9]+", token) or not token.lstrip("0")
                or (all(v == "identity" for v in coding) and token.lstrip("0") != str(len(wire.content)))):
            raise ValueError("Invalid Evals response length")

    def unique(pairs):
        value = dict(pairs)
        if len(value) != len(pairs):
            raise ValueError("Duplicate Evals response field")
        return value

    def invalid(_):
        raise ValueError("Invalid Evals JSON number")

    try:
        data = json.loads(wire.content.decode("utf-8"), object_pairs_hook=unique, parse_constant=invalid)
    except RecursionError:
        raise ValueError("Invalid Evals response JSON") from None
    if not isinstance(data, dict):
        raise ValueError("Invalid Evals response object")
    items = data.get("data") if page else [data]
    if not isinstance(items, list) or any(
            not isinstance(item, dict) or not _counter(item.get("created_at")) for item in items):
        raise ValueError("Invalid Evals response items or timestamps")
    if any(item.get("object") == "eval.run.output_item" and not _counter(item.get("datasource_item_id"))
           for item in items):
        raise ValueError("Invalid Evals datasource_item_id")
    return data


def checked_eval_reads(client):
    """Use this private view for SDK Evals GETs, including raw and subsequent pages.

    Keep using raw.parse(to=EvalRun) or raw.parse(to=EvalPage[EvalRun]).
    The SDK binds subsequent pages to this view. Close the original client.
    """
    scoped = _receipt_client(client)
    # SDK copies can silently reset this option. In particular, a later
    # page must not coerce a bad continuation flag into a valid one.
    scoped._strict_response_validation = True
    request = scoped.request

    def get(cast_to, options, *args, **kwargs):
        path = options.url
        if (str(options.method).lower() != "get" or kwargs.get("stream")
                or not isinstance(path, str) or not re.fullmatch(
                    r"/evals(?:/[\w-]+(?:/runs(?:/[\w-]+(?:/output_items(?:/[\w-]+)?)?)?)?)?",
                    path, flags=re.ASCII)):
            raise ValueError("Expected a named Evals GET")
        parts = path.strip("/").split("/")
        page = len(parts) % 2 == 1
        model = (EvalDefinition, EvalRun, EvalOutputItem)[(len(parts) - 1) // 2]
        headers = dict(options.headers) if isinstance(options.headers, Mapping) else {}
        raw_header = "X-Stainless-Raw-Response"
        raw_values = [v for k, v in headers.items() if k.lower() == raw_header.lower()]
        if raw_values and raw_values != ["true"]:
            raise ValueError("Expected a non-streaming Evals read")
        if not raw_values:
            headers[raw_header] = "true"
        options.headers = headers
        options.max_retries = 0
        options.follow_redirects = False

        def checked(raw):
            data = _read_json(raw, page=page)
            if page and data.get("object") != "list":
                raise ValueError("Expected an Evals page")
            for item in data["data"] if page else [data]:
                parsed = (model.model_validate(item, strict=True) if hasattr(pydantic, "model_validator")
                          else model.parse_obj(item))
                identifiers = (*_parent(parsed), parsed.id)
                if (identifiers[:-1] if page else identifiers) != tuple(parts[1::2]):
                    raise ValueError("Evals result does not belong to this request")
            return raw if raw_values else raw.parse()

        async def checked_async(result):
            return checked(await result)

        result = request(cast_to, options, *args, **kwargs)
        return checked_async(result) if isawaitable(result) else checked(result)

    scoped.request = get
    return scoped


def recover_eval_write(client, target, request, *, key, capabilities) -> EvalDefinition | EvalRun:
    """Look up an original keyed POST once and return the current owned resource."""
    options, parent, run = _lookup(target, request, key, capabilities)
    value = _guard_operation_headers(_receipt_client(client)).post(target[3:], **options)
    return _recovered(_read_json(value), parent, run)


async def recover_eval_write_async(client, target, request, *, key, capabilities) -> EvalDefinition | EvalRun:
    """Async lookup with no automatic retry or fallback to the original mutation."""
    options, parent, run = _lookup(target, request, key, capabilities)
    value = await _guard_operation_headers(_receipt_client(client)).post(target[3:], **options)
    return _recovered(_read_json(value), parent, run)


ItemT = TypeVar("ItemT", bound=EvalDefinition | EvalRun | EvalOutputItem)
_cursor_lock = Lock()


def _parent(item):
    if item.object == "eval":
        return ()
    if item.object == "eval.run":
        return (item.eval_id,)
    return item.eval_id, item.run_id


def _requested_parent(url):
    # SDK base URLs may include a reverse proxy prefix.
    parts = urlsplit(str(url)).path.rstrip("/").split("/")
    if (len(parts) >= 5 and parts[-5] == "evals" and parts[-3] == "runs"
            and parts[-1] == "output_items"):
        return unquote(parts[-4]), unquote(parts[-2])
    if len(parts) >= 3 and parts[-3] == "evals" and parts[-1] == "runs":
        return (unquote(parts[-2]),)
    if parts[-1] == "evals":
        return ()
    return None


def _check_cursors(items, first_id, last_id, has_more):
    if items:
        if not first_id or not last_id or (first_id, last_id) != (items[0].id, items[-1].id):
            raise ValueError("Evals page cursors do not match its first and last records")
    elif first_id or last_id or has_more:
        raise ValueError("An empty Evals page cannot have a continuation or record IDs")
    parent = _parent(items[0]) if items else ()
    if not all(parent):
        raise ValueError("Empty Evals page parent ID")
    keys = {}
    for item in items:
        if _parent(item) != parent:
            raise ValueError("Inconsistent Evals page parent")
        if not isinstance(item.id, str) or not item.id or item.id in keys:
            raise ValueError("Missing or repeated Evals record ID")
        keys[item.id] = None
        if item.object == "eval.run.output_item":
            # q4t atomically commits one output for each source row. The integer
            # row index and the string resource ID occupy disjoint key spaces.
            index = item.datasource_item_id
            if type(index) is not int or not 0 <= index < 2**53 or index in keys:
                raise ValueError("Invalid or repeated Evals datasource_item_id")
            keys[index] = None
    return parent, keys


class _EvalCursorFields(BaseModel):
    object: Literal["list"]
    first_id: pydantic.StrictStr
    last_id: pydantic.StrictStr
    has_more: pydantic.StrictBool
    _parent_ids: tuple[str, ...] = pydantic.PrivateAttr(default=())
    _cursors: dict[str | int, None] = pydantic.PrivateAttr(default_factory=dict)
    _cursor_count: int = pydantic.PrivateAttr(default=0)

    def next_page_info(self):
        if not self.has_more:
            return None
        return super().next_page_info()

    def _set_private_attributes(self, *args, **kwargs):
        # The SDK binds the original request here for both raw and subsequent pages.
        super()._set_private_attributes(*args, **kwargs)
        # Non-strict SDK construction can skip the pydantic validators.
        self._parent_ids, self._cursors = _check_cursors(
            self.data, self.first_id, self.last_id, self.has_more)
        parent = _requested_parent(self._options.url)
        if self.data and parent is not None and self._parent_ids != parent:
            raise ValueError("Evals page does not belong to the requested parent")
        after = (self._options.params or {}).get("after")
        if isinstance(after, str) and after:
            if after in self._cursors:
                raise ValueError("Evals returned a repeated continuation cursor")
            self._cursors[after] = None
        self._cursor_count = len(self._cursors)

    def _continue_with(self, page):
        if not page.data:
            return page
        if page._parent_ids != self._parent_ids:
            raise ValueError("Evals page parent changed during pagination")
        if (page._options.params or {}).get("after") != self.last_id:
            raise ValueError("Evals continuation lost its previous cursor")
        with _cursor_lock:
            cursors = self._cursors
            if len(cursors) > self._cursor_count:
                # An explicit retry from an earlier page starts an independent branch.
                cursors = dict.fromkeys(islice(cursors, self._cursor_count))
            # Only the request's own cursor is expected to be in both maps.
            # Check the entire page before committing anything to a shared branch.
            if any(key != self.last_id and key in cursors for key in page._cursors):
                raise ValueError("Evals returned a repeated continuation cursor")
            cursors.update(page._cursors)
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

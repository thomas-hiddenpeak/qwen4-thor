"""Recover a two-turn release lookup from a private, per-operation directory.

The application owns the directory, scope (endpoint and tenant), and approved
record. Send each creation once. After an interruption use only the lookup
client with the saved body and key. Never dispatch unverified stream deltas.
"""
import asyncio
import base64
from contextlib import closing, contextmanager
from copy import copy
from dataclasses import replace
import hashlib
import inspect
import json
import os
from pathlib import Path
import re
import secrets
import sys

from tools.examples import chat_client
from tools.examples.project_records import ProjectRecords
from tools.project_tasks import store
from tools.serve_responses import stream_client as responses


class UnresolvedRead(RuntimeError):
    """A previous process claimed the read but left no usable result."""


_LOOKUP_ERRORS = {
    "lookup_busy": "release lookup already in progress",
    "lookup_no_proof": "no final release proof available locally",
    "lookup_unresolved": "inspect unresolved release lookup",
    "lookup_refused": "release lookup refused",
    "lookup_no_call": "release lookup ended without a tool call",
    "lookup_mismatch": "answer does not match the pinned publication",
    "lookup_invalid": "invalid release lookup or receipt",
    "lookup_remote": "release lookup received an in-band service error",
    "lookup_failed": "local release lookup failed",
}


class ReleaseLookupError(ValueError):
    """A local application decision, distinct from HTTP and SDK errors."""

    def __init__(self, code, message=None):
        self.code = code
        super().__init__(message or _LOOKUP_ERRORS[code])


def release_lookup_error_code(error):
    """Return a local lookup code or None. Never trust an upstream code field."""
    if isinstance(error, ReleaseLookupError):
        return error.code
    if isinstance(error, UnresolvedRead):
        return "lookup_unresolved"
    if isinstance(error, BlockingIOError):
        return "lookup_busy"
    if (isinstance(error, responses.ResponseStreamError) or
            isinstance(error, chat_client.RemoteError) and error.status == 200):
        return "lookup_remote"
    if isinstance(error, (chat_client.ProtocolError, responses.ResponseStreamProtocolError)):
        return "lookup_invalid"
    return None


def _lookup_failure(code):
    # An older peer has no code. Never infer the outcome from prose or
    # include arbitrary pipe data in a public exception.
    if not isinstance(code, str) or code not in _LOOKUP_ERRORS:
        code = "lookup_failed"
    if code == "lookup_unresolved":
        return UnresolvedRead(_LOOKUP_ERRORS[code])
    if code == "lookup_busy":
        return BlockingIOError(_LOOKUP_ERRORS[code])
    return ReleaseLookupError(code)


def _invalid(message):
    return ReleaseLookupError("lookup_invalid", message)


def _save(path, value):
    store.write_new(path, store.encode(dict(value=value, sha256=store.digest(value))))


def _load(path):
    if store.private(path).st_size > 65536:
        raise _invalid("oversized lookup receipt")
    data = path.read_bytes()
    try:
        value = json.loads(data)["value"]
        expected = store.encode(dict(value=value, sha256=store.digest(value)))
    except (KeyError, TypeError, ValueError, RecursionError):
        raise _invalid("invalid lookup receipt") from None
    if not isinstance(value, dict) or data != expected:
        raise _invalid("invalid lookup receipt")
    return value


def _scope(scope):
    if not isinstance(scope, str) or not 1 <= len(scope) <= 1024:
        raise ValueError("expected a trusted endpoint and tenant scope")
    return store.digest(scope)


def _release_tool(model, record, sha256):
    if (not isinstance(model, str) or not 1 <= len(model) <= 256
            or not isinstance(record, str)
            or not re.fullmatch(r"docs/evidence/[A-Za-z0-9_-]+/issued\.json", record)
            or not isinstance(sha256, str) or not re.fullmatch("[0-9a-f]{64}", sha256)):
        raise ValueError("expected a model and a pinned public issuance record")
    return dict(name="read_release_record", strict=True,
                description="Read the device publication revision.",
                parameters=dict(type="object", properties={}, required=[],
                                additionalProperties=False))


def _release_schema():
    return dict(type="object", properties=dict(publication_revision=dict(type="integer")),
                required=["publication_revision"], additionalProperties=False)


def _require_response_reader():
    required = ("_response_api", "_message_phase", "_check_recovery_stream", "_dispatch_answer",
                "_RecoveryDecoder", "_RecoveryRecords", "_stream_diagnostic",
                "_refusal_marker", "_refused", "_Messages", "_call_item", "_Terminal", "_retrieval", "_retrieved",
                "_check_client_tool_echo", "_guard_operation_headers", "_short_text", "_poll_binding")
    if not all(callable(getattr(responses, name, None)) for name in required):
        raise ValueError("use the Responses reader from the same source checkout")


def prepare(directory, *, scope, model, record, sha256):
    """Persist both keys and the first body before starting a new operation."""
    _require_response_reader()
    intent = _response_intent(_scope(scope), model, record, sha256, secrets.token_hex(16))
    _begin(directory, intent)
    return intent["call"]


def _response_intent(scope, model, record, sha256, job):
    tool = dict(type="function", **_release_tool(model, record, sha256))
    body = dict(model=model, temperature=0, reasoning=dict(effort="none"),
                max_output_tokens=128, store=True, background=True, stream=False,
                metadata=dict(job=job, turn="call"), tools=[tool],
                parallel_tool_calls=False,
                tool_choice=dict(type="function", name=tool["name"]),
                instructions="Call read_release_record with {} to obtain the real revision.",
                input="Please look up the actual device publication revision now.")
    return dict(version=1, scope=scope, record=record, sha256=sha256,
                call=dict(key=job + "-call", body=body), answer_key=job + "-answer")


def _begin(directory, intent):
    root = store.local(directory)
    root.mkdir(mode=0o700)
    store.private(root, True)
    store.sync(root.parent)
    if intent["version"] == _RESPONSES_FORMAT:
        # Generate a separate local checkpoint key. The SDK credential never
        # signs a receipt and never enters the operation directory.
        store.write_new(root / "poll-key", secrets.token_bytes(32))
        _PollHistory(root, intent, intent["call"]).create()
    _save(root / "intent", intent)


def _operation_job(intent):
    try:
        job = intent["call"]["body"]["metadata"]["job"]
    except (KeyError, TypeError):
        raise _invalid("missing Responses job") from None
    if not isinstance(job, str) or not re.fullmatch("[0-9a-f]{32}", job):
        raise _invalid("invalid Responses job")
    return job


@contextmanager
def _manual_intent(directory, scope, *, exclusive):
    root = store.local(directory)
    store.private(root, True)
    with store.lock(root / "intent", exclusive=exclusive):
        intent = _load(root / "intent")
        job = _operation_job(intent)
        try:
            expected = _response_intent(_scope(scope), intent["call"]["body"].get("model"),
                                        intent.get("record"), intent.get("sha256"), job)
        except ValueError:
            raise _invalid("invalid manual Responses operation") from None
        # Dict equality treats e.g. stream=False and stream=0 as interchangeable.
        if store.encode(intent) != store.encode(expected):
            raise _invalid("unrelated manual Responses operation")
        yield root, intent


def original(directory, *, scope):
    """Return the original creation for receipt lookup, never automatic resend."""
    with _manual_intent(directory, scope, exclusive=False) as (root, intent):
        claim = _checked_claim(root, intent)
        if claim is not None and os.path.lexists(root / "result"):
            _checked_result(root, intent, claim)
        return intent["call"]


def _valid_response_id(value):
    return isinstance(value, str) and re.fullmatch(r"resp_[A-Za-z0-9_-]{1,123}", value) is not None


def _check_call_pin(root, intent, rid):
    # Only a pending first creation writes this file. Once a claim exists,
    # the caller skips polling but the original ID still binds both turns.
    path = root / "call-id"
    if os.path.lexists(path) and _load(path) != dict(operation=store.digest(intent["call"]), id=rid):
        raise UnresolvedRead("unrelated first-turn response ID")


def _checked_claim(root, intent, poll=None):
    """Reconcile the first decision under the intent lock, before any I/O to the service."""
    end, result, claim = (root / name for name in ("call-end", "result", "claim"))
    def check_poll(row, rid):
        if poll is not None:
            poll.restore(expected_id=rid, repair=False)
            if row.get("poll") != poll.digest.hex():
                raise UnresolvedRead("unrelated first-turn polling history")

    if os.path.lexists(root / "result-proof") and (
            intent["version"] != 1 or not os.path.lexists(claim) or not os.path.lexists(result)):
        raise UnresolvedRead("incomplete manual result publication")
    if not os.path.lexists(end):
        if os.path.lexists(claim):
            binding = _load(claim)
            rid = binding.get("response_id")
            keys = {"intent", "response_id", "call_id", "arguments"}
            if poll is not None:
                keys.add("poll")
            if (binding.keys() != keys
                    or binding["intent"] != store.digest(intent) or not _valid_response_id(rid)
                    or not isinstance(binding["call_id"], str) or not binding["call_id"]
                    or not isinstance(binding["arguments"], str)
                    or not re.fullmatch("[0-9a-f]{64}", binding["arguments"])):
                raise _invalid("unrelated Responses tool claim")
            _check_call_pin(root, intent, rid)
            check_poll(binding, rid)
            return binding
        if os.path.lexists(result):
            raise UnresolvedRead("result without a claim or terminal")
        return None
    if os.path.lexists(claim) or not os.path.lexists(result):
        raise UnresolvedRead("inconsistent tool decision")
    row = _load(result)
    code = row.get("code")
    rid = row.get("response_id")
    if (row.get("intent") != store.digest(intent) or not _valid_response_id(rid)
            or code not in ("lookup_refused", "lookup_no_call")
            or row.get("status") not in ("completed", "failed", "cancelled", "incomplete")
            or (code == "lookup_refused" and row["status"] != "completed")
            or _load(end) != dict(result=store.digest(row))):
        raise UnresolvedRead("unrelated first-turn terminal")
    _check_call_pin(root, intent, rid)
    check_poll(row, rid)
    raise ReleaseLookupError(code)


def _check_lookup_terminal(resource, *, first_turn):
    # Generic readers permit projected failures. Require output and failure
    # details before making an irreversible decision in either turn.
    output, rid, status = resource.get("output"), resource["id"], resource["status"]
    if (not isinstance(output, list) or len(output) > 512
            or (status == "failed" and not isinstance(resource.get("error"), dict))
            or (status == "incomplete" and not isinstance(resource.get("incomplete_details"), dict))):
        raise _invalid("incomplete lookup terminal")
    messages = responses._Messages(False)
    seen = set()
    for item in output:
        if (not isinstance(item, dict) or not responses._short_text(item.get("id"), 1024)
                or item["id"] in seen
                or item.get("status") not in ("completed", "incomplete", "in_progress")
                or item.get("agent") is not None):
            raise _invalid("invalid lookup item")
        seen.add(item["id"])
        kind = item.get("type")
        if kind in ("message", "reasoning"):
            responses._message_phase(item, rid)
            messages._snapshot(item, rid)
        elif first_turn and kind == "function_call":
            # An interrupted call may have a partial JSON argument string.
            # Check its shape without parsing, dispatching or persisting it.
            identity, _, _ = responses._call_item(item, rid)
            if identity[3:] != ("read_release_record", None, False, "direct", None):
                raise _invalid("unexpected first-turn tool")
        else:
            raise _invalid("unexpected lookup item")


def _call_end_code(resource):
    _check_lookup_terminal(resource, first_turn=True)
    if resource["status"] == "completed":
        if not responses._refused(resource["output"]):
            raise _invalid("missing first-turn call or refusal")
        return "lookup_refused"
    return "lookup_no_call"


def _binding(root, intent, resource, poll=None):
    _require_response_reader()
    body = intent["call"]["body"]
    # Both automatic and manual handoffs require a confirmed catalog.
    # A reduced item projection can never authorize a project read.
    if not resource.get("tools"):
        raise _invalid("missing release function declaration")
    if (resource.get("store") is not True or resource.get("background") is not True
            or resource.get("metadata") != body["metadata"]
            or not _valid_response_id(resource.get("id"))):
        raise _invalid("unrelated stored operation")
    _check_call_pin(root, intent, resource["id"])
    proof = poll.proof() if poll is not None else {}
    calls = responses.response_client_calls(resource, request=body)
    if not calls and not os.path.lexists(root / "claim"):
        # Only a validated, bound terminal reaches here. Pending states,
        # broken replies and unverified projections remain recoverable.
        code = _call_end_code(resource)
        row = dict(intent=store.digest(intent), response_id=resource["id"], status=resource["status"],
                   code=code, **proof)
        # Older readers already stop on a result without a claim. Publish
        # that guard first. Losing either file leaves an unresolved operation.
        _save(root / "result", row)
        _save(root / "call-end", dict(result=store.digest(row)))
        raise ReleaseLookupError(code)
    if len(calls) != 1:
        raise _invalid("expected one completed release lookup")
    call = calls[0]
    # The general reader selects client calls from mixed tool histories.
    # This first turn has no prior tools or delegates. Check all siblings
    # before publishing a claim or returning a previously saved result.
    if any(not isinstance(item, dict) or item.get("agent") is not None
           or (item is not call and item.get("type") not in ("message", "reasoning"))
           for item in resource["output"]):
        raise _invalid("unrelated first-turn release output")
    if (call["type"] != "function_call" or call["name"] != "read_release_record"
            or not isinstance(call["arguments"], str)
            or json.loads(call["arguments"]) != {}
            or not isinstance(call["call_id"], str) or not call["call_id"]):
        raise _invalid("unexpected release tool or arguments")
    return dict(intent=store.digest(intent), response_id=resource["id"],
                call_id=call["call_id"], arguments=store.digest(call["arguments"]), **proof)


def _read_revision(intent):
    # This example accepts the published three-line header only. Refuse a
    # changed file or layout instead of supplying a guessed revision.
    source = ProjectRecords(store.ROOT).read(dict(
        path=intent["record"], start_line=4, line_count=3))["source"]
    match = re.fullmatch(r'4:\s*"publication": \{\n5:\s*"status": "PASS",'
                         r'\n6:\s*"publication_revision": ([1-9][0-9]*),',
                         source["text"])
    if source["truncated"] or source["sha256"] != intent["sha256"] or not match:
        raise _invalid("issuance record changed or malformed")
    return dict(publication_revision=int(match[1]), citation=source["citation"],
                sha256=source["sha256"])


def answer_request(directory, *, scope, resource):
    """Accept a recovered completed JSON resource, then read at most once.

    Returns (saved creation, source proof, executed_now). Only the process
    reporting executed_now may initiate the second creation. All other callers
    must look up its receipt, even if a network send cannot be confirmed.
    """
    with _manual_intent(directory, scope, exclusive=True) as (root, intent):
        claim = _checked_claim(root, intent)
        binding = _binding(root, intent, resource)
        if claim is not None:
            if claim != binding:
                raise _invalid("different call already claimed this operation")
            saved = _checked_result(root, intent, binding)
            return saved["answer"], saved["source"], False
        saved = _commit_read(root, intent, binding)
        return saved["answer"], saved["source"], True


_RESPONSES_FORMAT = "responses-release-v7"
_CHAT_FORMAT = "chat-release-v5"
# Both stored creations in this example request server-generated IDs.
_CHAT_GENERATED_ID = re.compile(r"chatcmpl-auto-[0-9a-f]{32}")
_RESPONSES_SETTINGS = ("responses-release-v6", _RESPONSES_FORMAT)
_RESPONSES_LEDGER = ("responses-release-v5", *_RESPONSES_SETTINGS)
_RESPONSES_PINNED_TAIL = ("responses-release-v4", *_RESPONSES_LEDGER)
_RESPONSES_HISTORY = ("responses-release-v3", *_RESPONSES_PINNED_TAIL)
_CHAT_PINNED_TAIL = ("chat-release-v4", _CHAT_FORMAT)
_CHAT_HISTORY = ("chat-release-v3", *_CHAT_PINNED_TAIL)


def _checked_source(saved, intent):
    source = saved.get("source")
    if (not isinstance(source, dict)
            or source.keys() != {"sha256", "publication_revision", "citation"}
            or source["sha256"] != intent["sha256"]
            or source["citation"] != f"[{intent['record']}:L4-L6]"
            or type(source["publication_revision"]) is not int or source["publication_revision"] <= 0):
        raise _invalid("invalid release source")
    return source


def _checked_result(root, intent, binding):
    """Rebuild the saved request without re-executing the claimed read."""
    if not os.path.lexists(root / "result"):
        raise UnresolvedRead("interrupted read requires reconciliation")
    saved = _load(root / "result")
    source = _checked_source(saved, intent)
    expected = dict(binding=binding, source=source, answer=_answer(intent, binding, source))
    proof = root / "result-proof"
    if intent["version"] == 1 and ("proof" in saved or os.path.lexists(proof)):
        expected["proof"] = "result-proof"
        if not os.path.lexists(proof):
            raise UnresolvedRead("missing manual result proof")
        if _load(proof) != dict(result=store.digest(saved)):
            raise _invalid("unrelated manual result proof")
    if store.encode(saved) != store.encode(expected):
        raise _invalid("unrelated Responses tool result")
    return saved


def _commit_read(root, intent, binding):
    _save(root / "claim", binding)
    source = _read_revision(intent)
    saved = dict(binding=binding, answer=_answer(intent, binding, source), source=source)
    version = intent["version"]
    if version == 1:
        # The manual result holds both the revision and its tool output.
        # Bind it separately before handing it out. The marker distinguishes
        # loss of the second file from a pre-existing single-file result.
        saved["proof"] = "result-proof"
        _save(root / "result-proof", dict(result=store.digest(saved)))
    if version in ("responses-release-v2", *_RESPONSES_HISTORY):
        _AnswerEvents(root, saved["answer"], version).create()
    if version in _RESPONSES_HISTORY:
        _AnswerHistory(root, saved["answer"], version).create()
    if version == _RESPONSES_FORMAT:
        _PollHistory(root, intent, saved["answer"]).create()
    _save(root / "result", saved)
    return saved


def _answer(intent, binding, source):
    revision = json.dumps(dict(publication_revision=source["publication_revision"]))
    first = intent["call"]["body"]
    followup = dict(first, stream=True, stream_options=dict(include_obfuscation=False),
                    previous_response_id=binding["response_id"], tool_choice="none",
                    metadata=dict(first["metadata"], turn="answer"),
                    instructions="Respond with only the numeric publication_revision "
                                 "from the returned tool result.",
                    input=[dict(type="function_call_output", call_id=binding["call_id"],
                                output=revision)])
    if intent.get("answer_format") == "json_schema":
        followup["instructions"] = ("Return the publication_revision integer from the tool "
                                    "result in the requested JSON object.")
        followup["text"] = dict(format=dict(type="json_schema", name="release", strict=True,
                                            schema=first["tools"][0]["output_schema"]))
    return dict(body=followup, key=intent["answer_key"])


def _matches_revision(reply, body, revision):
    if "text" in body:
        text = responses.response_structured_text(reply, request=body)
        # Preserve the reader's exact JSON numbers. A nearby fraction must
        # never round to the revision in the pinned record.
        return (text is not None
                and responses._json_object(text, reply["id"]) == {"publication_revision": revision})
    content = reply["output"][-1]["content"]
    return (len(content) == 1 and content[0]["type"] == "output_text"
            and content[0]["text"] == str(revision))


def _wire(value):
    if isinstance(value, dict):
        return value
    return value.model_dump(mode="json", by_alias=True, exclude_unset=True)


def _answer_event(frame):
    """Decode one normalized data frame, only after _RecoveryRecords validation."""
    data = b"\n".join(line[6:] for line in frame.split(b"\n") if line.startswith(b"data: "))
    event = json.loads(data)
    if event.get("error") is not None:
        # Legacy errors have no type. The SDK would raise a generic APIError
        # and the Node peer would hand a typeless record to the terminal.
        # Only the operation directory can supply an ID for a later resume.
        failure = responses.ResponseStreamError(event["error"], None)
        failure.event = event
        raise failure
    return event


class _AnswerRecords:
    """Inspect checked bytes before SDK conversion, retaining normal SDK types."""

    def __init__(self, records):
        self.records = records

    def feed(self, chunk):
        for frame in self.records.feed(chunk):
            _answer_event(frame)
            yield frame

    def finish(self):
        self.records.finish()


def _check_answer_stream(stream):
    responses._check_recovery_stream(stream, None)
    decoder = getattr(stream, "_decoder", None)
    if isinstance(decoder, responses._RecoveryDecoder):
        decoder.records = _AnswerRecords(decoder.records)


class ResponsesReleaseLookup:
    """Resume a stored JSON tool turn and SSE answer using either Python SDK client.

    On ResponsePending, let the caller choose when to resume. Never poll,
    retry an ambiguous send or dispatch an event delta on the caller's behalf.
    Keep beta and structured unchanged on every opening of the operation
    directory. Structured mode checks the same schema on both turns.
    Preserve the entire private directory, including the local polling key.
    Omit capabilities on resume to verify an existing local proof only.
    """

    def __init__(self, directory, api, *, tenant, model, record, sha256, beta=False,
                 structured=False):
        # Check the matching reader before starting any part of the lookup.
        _require_response_reader()
        if type(beta) is not bool:
            raise ValueError("expected a boolean Responses beta selector")
        if type(structured) is not bool:
            raise ValueError("expected a boolean structured answer selector")
        self._beta = beta
        self._structured = structured
        self.root = store.local(directory)
        self.api = api
        self.tenant = _scope(tenant)
        self.options = dict(model=model, record=record, sha256=sha256)

    def _identity(self):
        _check_static_client(self.api)
        return [str(self.root), self.tenant, str(self.api.base_url),
                self.api.api_key, getattr(self.api, "organization", None),
                getattr(self.api, "project", None)]

    def _expected(self, job, version=_RESPONSES_FORMAT):
        binding = self._identity()
        if version in _RESPONSES_PINNED_TAIL:
            binding.append(version)
        # Preserve the exact scope and layout of existing default operations.
        # Include the selector in the beta binding as well as the intent, so
        # dropping the field cannot turn the record into a default operation.
        if self._beta:
            if version not in _RESPONSES_HISTORY:
                raise _invalid("legacy Responses operations use the default endpoint")
            binding.append("beta=true")
        if self._structured:
            if version not in _RESPONSES_HISTORY:
                raise _invalid("legacy Responses operations use plain text")
            binding.append("answer=json_schema")
        intent = _response_intent(store.digest(binding), **self.options, job=job)
        if self._beta:
            intent["selector"] = "beta=true"
        if self._structured:
            intent["answer_format"] = "json_schema"
            intent["call"]["body"]["tools"][0]["output_schema"] = _release_schema()
        return dict(intent, version=version)

    def start(self, *, capabilities):
        return self._drive(capabilities, start=True)

    def resume(self, *, capabilities=None):
        return self._drive(capabilities, start=False)

    async def start_async(self, *, capabilities):
        return await self._drive_async(capabilities, start=True)

    async def resume_async(self, *, capabilities=None):
        return await self._drive_async(capabilities, start=False)

    def _open(self, capabilities, start, *, asynchronous):
        if inspect.iscoroutinefunction(getattr(self.api, "request", None)) != asynchronous:
            raise TypeError("use the matching sync or async SDK client")
        # Even an offline proof must use the original unmodified endpoint.
        responses._response_api(self.api, None, self._beta, {}, writing=True)
        return self._steps(capabilities, start=start)

    def _check_scope(self, identity):
        if identity != self._identity():
            raise ValueError("SDK scope changed during release lookup")

    def _request(self, step, identity):
        self._check_scope(identity)
        options = dict(step["options"])
        rid = step.get("id")
        api = responses._response_api(self.api, rid, self._beta, options, writing=not rid)
        return api.retrieve(rid, **options) if rid else api.create(**options)

    def _accept(self, steps, identity, value):
        # A single transition may claim a tool read or commit a final receipt.
        # For async callers, check in the worker after any executor queueing.
        self._check_scope(identity)
        return steps.send(value)

    async def _advance(self, steps, identity, value):
        # Finish a running local transition before closing the writer lock.
        work = asyncio.get_running_loop().run_in_executor(
            None, self._accept, steps, identity, value)
        return await _finish_local(work)

    def _handoff(self, identity, step):
        # Outside the handler, a scope failure cannot chain a notice
        # containing the original ID. The writer lock is already released.
        self._check_scope(identity)
        if isinstance(step, responses.ResponsePending):
            raise step
        return step["proof"]

    def _drive(self, capabilities, *, start):
        identity = self._identity()
        try:
            with closing(self._open(capabilities, start, asynchronous=False)) as steps:
                step = next(steps)
                while "proof" not in step:
                    reply = self._request(step, identity)
                    if not step["options"].get("stream"):
                        step = self._accept(steps, identity, reply)
                        continue
                    with reply as stream:
                        self._check_scope(identity)
                        _check_answer_stream(stream)
                        for event in stream:
                            self._accept(steps, identity, event)
                    step = self._accept(steps, identity, _END)
        except responses.ResponsePending as pending:
            step = pending
        return self._handoff(identity, step)

    async def _drive_async(self, capabilities, *, start):
        identity = self._identity()
        try:
            with closing(self._open(capabilities, start, asynchronous=True)) as steps:
                step = await self._advance(steps, identity, None)
                while "proof" not in step:
                    reply = await self._request(step, identity)
                    if not step["options"].get("stream"):
                        step = await self._advance(steps, identity, reply)
                        continue
                    async with reply as stream:
                        self._check_scope(identity)
                        _check_answer_stream(stream)
                        async for event in stream:
                            await self._advance(steps, identity, event)
                    step = await self._advance(steps, identity, _END)
        except responses.ResponsePending as pending:
            step = pending
        return self._handoff(identity, step)

    def _steps(self, capabilities, *, start):
        # Only the SDK transport varies. Keep one writer across both turns
        # and one validation path for every client, including local reopens.
        if start:
            intent = self._expected(secrets.token_hex(16))
            self._check(intent, capabilities)
            _begin(self.root, intent)
        proof = yield from self._run(capabilities, start=start)
        yield {"proof": proof}

    @staticmethod
    def _check(intent, capabilities):
        call = intent["call"]
        responses._recovery_options(call["body"], call["key"], capabilities, False, None)

    def _run(self, capabilities, *, start):
        root = store.local(self.root)
        store.private(root, True)
        with store.lock(root / "intent"):
            intent = _load(root / "intent")
            version = intent.get("version")
            if version not in ("responses-release-v1", "responses-release-v2", *_RESPONSES_HISTORY):
                raise _invalid("unexpected Responses operation")
            job = _operation_job(intent)
            if store.encode(intent) != store.encode(self._expected(job, version)):
                raise _invalid("unrelated Responses operation")
            tracked = version == _RESPONSES_FORMAT
            poll = _PollHistory(root, intent, intent["call"]) if tracked else None
            binding = _checked_claim(root, intent, poll)
            result, final = root / "result", root / "final"
            if binding is not None:
                saved = _checked_result(root, intent, binding)
                source = saved["source"]
                if os.path.lexists(final):
                    receipt = _load(final)
                    answer = receipt.get("answer")
                    if not isinstance(answer, dict):
                        raise _invalid("missing Responses answer")
                    rid = answer.get("response_id")
                    if (receipt.get("result") != store.digest(saved)
                            or not _valid_response_id(rid)
                            or rid == binding["response_id"]
                            or store.encode(answer) != store.encode(self._proof(rid, binding, source))):
                        raise _invalid("unrelated Responses answer")
                    if os.path.lexists(root / "answer-id"):
                        pin = _load(root / "answer-id")
                        if pin != dict(operation=store.digest(saved["answer"]), id=rid):
                            raise _invalid("unrelated Responses answer ID")
                    if version in _RESPONSES_PINNED_TAIL:
                        terminal = _AnswerEvents(root, saved["answer"], version).replay(saved["answer"]["body"], rid)
                        if tracked:
                            answer_poll = _PollHistory(root, intent, saved["answer"])
                            answer_poll.restore(expected_id=rid, repair=False)
                            answer_poll.for_read(terminal)
                            if receipt.get("poll") != answer_poll.digest.hex():
                                raise UnresolvedRead("unrelated final polling history")
                    if version in _RESPONSES_HISTORY or "history" in receipt:
                        history = _AnswerHistory(root, saved["answer"], version)
                        publish = history.plan_restore(expected_id=rid, repair=capabilities is not None)
                        if history.rid != rid or history.digest.hex() != receipt.get("history"):
                            raise UnresolvedRead("unrelated final answer history")
                        if publish is not None:
                            publish()
                    return answer
                # The normal answer path can repair a pin and GET it without
                # consulting creation capabilities. Stop before either action.
                if capabilities is None:
                    raise ReleaseLookupError("lookup_no_proof")
                create_answer = False
            else:
                if any(os.path.lexists(p) for p in (result, final, root / "answer-id",
                                                   root / "answer-events", root / "answer-history",
                                                   root / "answer-tip", root / "answer-tip.next",
                                                   root / "answer-poll-history", root / "answer-poll-tip",
                                                   root / "answer-poll-tip.next")):
                    raise UnresolvedRead("Responses result missing its claim")
                if capabilities is None:
                    raise ReleaseLookupError("lookup_no_proof")
                self._check(intent, capabilities)
                first = yield from self._turn(intent["call"], capabilities, create=start, poll=poll)
                binding = _binding(root, intent, first, poll)
                saved = _commit_read(root, intent, binding)
                create_answer = True
            log = None if version == "responses-release-v1" else _AnswerEvents(root, saved["answer"], version)
            history = _AnswerHistory(root, saved["answer"], version)
            answer_poll = _PollHistory(root, intent, saved["answer"]) if tracked else None
            reply = yield from self._turn(saved["answer"], capabilities, create=create_answer,
                                          log=log, history=history, poll=answer_poll)
            history.observe(reply)
            source = saved["source"]
            output = reply["output"]
            if (reply["id"] == binding["response_id"] or reply["status"] != "completed"
                    or not output
                    or any(item["type"] != "message" or item["role"] != "assistant"
                           or item["status"] != "completed" or item.get("agent") is not None
                           for item in output)
                    or any(item.get("phase") != "commentary" for item in output[:-1])
                    or output[-1].get("phase") not in (None, "final_answer")):
                raise _invalid("invalid answer for the pinned publication")
            if any(responses._refusal_marker(part) for item in output for part in item["content"]):
                raise ReleaseLookupError("lookup_refused", "release lookup refused for the pinned publication")
            if not _matches_revision(reply, saved["answer"]["body"], source["publication_revision"]):
                raise ReleaseLookupError("lookup_mismatch")
            proof = self._proof(reply["id"], binding, source)
            polling = answer_poll.proof() if tracked else {}
            _save(final, dict(result=store.digest(saved), answer=proof, history=history.digest.hex(), **polling))
            return proof

    @staticmethod
    def _proof(rid, binding, source):
        return dict(response_id=rid, previous_response_id=binding["response_id"],
                    call_id=binding["call_id"], **source)

    def _turn(self, operation, capabilities, *, create, log=None, history=None, poll=None):
        body, key = operation["body"], operation["key"]
        path = self.root / ("answer-id" if body["stream"] else "call-id")
        digest = store.digest(operation)
        pin = None
        if os.path.lexists(path):
            pin = _load(path)
            # Only an absent file permits deriving the ID from response.created.
            # Validate before replay, legacy log creation or finishing a pending tip.
            if (create or pin.keys() != {"operation", "id"} or pin["operation"] != digest
                    or not _valid_response_id(pin["id"])):
                raise _invalid("unrelated Responses polling record")
        # Reconcile all available IDs before publishing a pending history tip,
        # repairing a missing record or asking the server for the original reply.
        rid = pin["id"] if pin is not None else None
        terminal = log.replay(body, rid, create=create) if log is not None else None
        if terminal is not None:
            rid = terminal.response_id
        binding = publish = None
        if poll is not None:
            # The first-turn receipt may be durable before call-id is saved.
            # For the answer a verified SSE creation must still exist.
            expected = ... if rid is None and not body["stream"] and not create else rid
            publish = poll.plan_restore(expected_id=expected)
            if pin is not None and not body["stream"] and poll.rid is None:
                raise UnresolvedRead("missing first-turn polling history")
            rid = rid or poll.rid
            binding = poll.for_read(terminal)
        if history is not None:
            if publish is None:
                history.prepare(rid)
            else:
                # A terminal observation cannot precede an unfinished poll
                # commit. Check the complete local state before either write.
                history.restore(expected_id=rid, repair=False)
                if history.rid is not None:
                    raise UnresolvedRead("pending poll after terminal answer")
        if publish is not None:
            publish()
        if rid is not None:
            if pin is None:
                _save(path, dict(operation=digest, id=rid))
            try:
                reply = yield from _retrieve(body, rid, binding)
            except responses.ResponsePending as pending:
                if poll is not None and history is not None and history.rid is not None:
                    raise responses.ResponseStreamProtocolError("Terminal answer returned to pending", rid) from None
                if poll is not None:
                    poll.observe(pending)
                raise
            return _wire(terminal.verify(reply, stored=True) if terminal is not None else reply)

        original, options = responses._recovery_options(body, key, capabilities, False, None)
        if create:
            options["extra_body"] = original
        reply = yield {"options": options}
        if not body["stream"]:
            try:
                resource = responses._recovered(reply, original, None, poll=binding)
            except responses.ResponsePending as pending:
                if poll is not None:
                    poll.observe(pending)
                _save(path, dict(operation=digest, id=pending.response_id))
                raise
            return _wire(responses.read_response_resource(resource, request=original))

        terminal = _terminal(original, None, retrieve=False)
        while reply is not _END:
            terminal.accept(responses._recovery_event(reply, original, terminal.response_id))
            # Pin each accepted event before requesting more bytes.
            kind = responses._field(reply, "type")
            if kind == "response.created":
                snapshot = responses._field(reply, "response")
                try:
                    responses._recovered(snapshot, original, terminal.response_id)
                except responses.ResponsePending as pending:
                    if log is not None:
                        log.record(store.encode(_wire(reply)))
                    _save(path, dict(operation=digest, id=pending.response_id))
            elif kind in responses._TERMINALS:
                # A transport fault can follow a complete terminal frame.
                # Bind only a verified snapshot before asking for more bytes.
                # finish() and delivery still require a clean end of stream.
                snapshot = terminal.verify(terminal.response, stored=False)
                history.observe(_wire(responses._recovered(snapshot, original, terminal.response_id)))
            elif log is not None:
                log.record(store.encode(_wire(reply)))
            reply = yield
        resource = terminal.finish()
        return _wire(responses._recovered(resource, original, terminal.response_id))


def _check_static_client(api):
    # A key callback can leave its last token in api_key while the SDK
    # resolves a different key just before sending the next request.
    transport = getattr(api, "_client", None)
    if (not isinstance(api.api_key, str) or not api.api_key
            or getattr(api, "_api_key_provider", None) is not None
            or getattr(api, "_workload_identity_auth", None) is not None
            or getattr(api, "_provider", None) is not None
            or getattr(transport, "auth", None) is not None):
        raise ValueError("expected a static SDK credential")
    reserved = {"authorization", "api-key", "x-api-key", "host", "idempotency-key",
                "openai-organization", "openai-project", "openai-beta", "x-stainless-retry-count"}
    reserved.update(name.encode("ascii") for name in tuple(reserved))
    for headers in (getattr(api, "_custom_headers", None), getattr(transport, "headers", None)):
        if headers and any(name.lower() in reserved for name in headers.keys()):
            raise ValueError("unexpected identity or routing header on release lookup")


_END = object()


def _terminal(body, rid, *, retrieve):
    # Same incremental checker as read_response_terminal[_async]. Commit a
    # terminal only after clean exhaustion, never on cancellation or failure.
    return responses._Terminal(rid, responses.ResponseStreamCursor(), retrieve,
                               body, None, None, None)


def _retrieve(body, rid, poll=None):
    options, checks = responses._retrieval(body, rid, False, (), None, None)
    reply = yield {"id": rid, "options": options}
    return responses._retrieved(reply, checks, poll)


async def _finish_local(work):
    try:
        return await asyncio.shield(work)
    except asyncio.CancelledError:
        while not work.done():
            try:
                await asyncio.shield(work)
            except asyncio.CancelledError:
                continue
            except Exception:
                break
        if not work.cancelled():
            work.exception()
        raise


class _EventLog:
    """A private, bounded chain of complete frames for one operation."""

    def __init__(self, path, operation, *, pin_tail=False):
        self.path = path
        self.head = bytes.fromhex(store.digest(operation))
        self.digest = self.head
        self.size = len(self.head)
        self.pin_tail = pin_tail

    def create(self):
        store.write_new(self.path, self.head)

    def check(self):
        for _ in self.frames():
            pass

    def _chain_start(self, header):
        if not self.pin_tail and header != self.head:
            raise UnresolvedRead("unrelated stream event record")
        return self.head

    def frames(self, *, for_append=False, with_prefix=False):
        if not os.path.lexists(self.path):
            raise UnresolvedRead("missing stream event record")
        before = store.private(self.path)
        if before.st_size > store.MAX_WIRE_BYTES:
            raise UnresolvedRead("oversized stream event record")
        raw = self.path.read_bytes()
        if len(raw) < 32:
            raise UnresolvedRead("unrelated stream event record")
        # In v4 the first 32 bytes track the *last* complete frame. The
        # trusted starting digest is derived from the operation, as before.
        # Check the entire bounded chain before exposing even its first frame.
        offset, digest = len(self.head), self._chain_start(raw[:32])
        frames = []
        while offset < len(raw):
            size = int.from_bytes(raw[offset:offset + 4], "big")
            check = raw[offset + 4:offset + 36]
            frame = raw[offset + 36:offset + 36 + size]
            if not size or len(frame) != size or hashlib.sha256(digest + frame).digest() != check:
                raise UnresolvedRead("damaged stream event record")
            frames.append((frame, offset, digest) if with_prefix else frame)
            offset, digest = offset + 36 + size, check
        if self.pin_tail and raw[:32] != digest:
            raise UnresolvedRead("stream event tail does not match its record")
        if for_append:
            self.size, self.digest = offset, digest
        yield from frames

    def record(self, frame):
        if self.size + len(frame) + 36 > store.MAX_WIRE_BYTES:
            raise UnresolvedRead("stream event budget exceeded")
        digest = hashlib.sha256(self.digest + frame).digest()
        record = len(frame).to_bytes(4, "big") + digest + frame
        self._commit(record)
        self.size += len(record)
        self.digest = digest

    def _commit(self, record):
        self._append(record)

    def _append(self, record):
        before = store.private(self.path)
        flags = os.O_RDWR if self.pin_tail else os.O_APPEND | os.O_WRONLY
        fd = os.open(self.path, flags | os.O_NOFOLLOW)
        try:
            current = os.fstat(fd)
            if not os.path.samestat(before, current) or current.st_size != self.size:
                raise UnresolvedRead("stream event record changed")
            if self.pin_tail:
                # The intent lock covers both writes. A tear between them
                # leaves a mismatched tail, never a valid shorter replay.
                if (os.pread(fd, 32, 0) != self.digest or
                        os.pwrite(fd, record, self.size) != len(record) or
                        os.pwrite(fd, record[4:36], 0) != 32):
                    raise UnresolvedRead("incomplete stream event commit")
            elif os.write(fd, record) != len(record):
                raise UnresolvedRead("incomplete stream event write")
            os.fsync(fd)
        finally:
            os.close(fd)


def _answer_ledger(reply, keys=("completed_at", "usage", "moderation", "q4t_moderation_usage")):
    # SDKs can expose integer seconds, cache writes or moderation counts
    # as floats. Normalize only exact equivalents in the verified ledgers.
    def numeric(value):
        if type(value) is float and value.is_integer() and abs(value) <= 2**53 - 1:
            return int(value)
        if isinstance(value, dict):
            return {k: numeric(v) for k, v in value.items()}
        if isinstance(value, list):
            return [numeric(v) for v in value]
        return value

    return [numeric(reply.get(key)) for key in keys]


def _answer_settings_v6(reply):
    # Freeze the reader's replay fields for this disk format. A future
    # extension of _replay_signature must not change old history digests.
    # Operation flags and metadata are checked against the saved request.
    settings = {k: reply.get(k) for k in (
        "model", "previous_response_id", "conversation", "prompt", "tools",
        "tool_choice", "parallel_tool_calls", "max_tool_calls", "text",
        "instructions", "reasoning", "truncation", "service_tier", "personality",
        "image", "access_programs", "q4t_access_program", "user", "safety_identifier",
        "prompt_cache_key", "prompt_cache_options", "prompt_cache_retention", "q4t_audio")}
    if settings["prompt_cache_retention"] == "in-memory":
        settings["prompt_cache_retention"] = "in_memory"
    numbers = _answer_ledger(reply, ("created_at", "temperature", "top_p",
                                     "max_output_tokens", "top_logprobs"))
    return [settings, numbers]


class _AnswerJournal(_EventLog):
    """Publish and restore answer history with the caller's own chain seed."""

    def __init__(self, root, seed, *, name="answer"):
        super().__init__(root / (name + "-history"), seed)
        self.tip, self.pending = root / (name + "-tip"), root / (name + "-tip.next")
        self.rid = self.prefix = None
        self.count = -1

    def exists(self):
        return any(os.path.lexists(p) for p in (self.path, self.tip, self.pending))

    def _tip_value(self, size, digest):
        return dict(size=size, digest=digest.hex())

    def _commit(self, record):
        # A clean cut at an earlier frame also passes the chain check. Reserve
        # the new tip before appending, then publish it after the log sync.
        _save(self.pending, self._tip_value(self.size + len(record), record[4:36]))
        self._append(record)
        self._publish()

    def _publish(self):
        os.replace(self.pending, self.tip)
        store.sync(self.path.parent)

    def restore(self, *, expected_id=..., repair=True):
        publish = self.plan_restore(expected_id=expected_id, repair=repair)
        if publish is not None:
            publish()

    def _check_published(self, expected):
        present = os.path.lexists(self.tip)
        if present != (expected is not None) or (present and _load(self.tip) != expected):
            raise UnresolvedRead("missing or mismatched answer history tip")

    def plan_restore(self, *, expected_id=..., repair=True):
        """Validate under the intent lock. Defer any disk repair to the caller."""
        previous = None
        for frame, size, digest in self.frames(for_append=True, with_prefix=True):
            if self.rid is not None:
                previous = self._tip_value(size, digest)
            self._restore_frame(json.loads(frame))
        # Chat can restore without an ID. For Responses an explicit None
        # means neither a polling file nor a creation event was present.
        if expected_id is not ... and self.rid not in (None, expected_id):
            raise UnresolvedRead("unrelated answer history ID")
        expected = self._tip_value(self.size, self.digest) if self.rid is not None else None
        if not os.path.lexists(self.pending):
            self._check_published(expected)
            return None
        if not repair:
            raise UnresolvedRead("interrupted answer history commit")
        staged = _load(self.pending)
        if staged == expected:
            # Already appended. The surviving tip must identify exactly the
            # preceding frame, or be absent for the very first publication.
            self._check_published(previous)
            return self._publish
        self._check_published(expected)
        return self._plan_append(staged, expected_id)

    def _plan_append(self, staged, expected_id):
        raise UnresolvedRead("interrupted answer history commit")


class _PollHistory(_AnswerJournal):
    """Keep only newly established observations, under the operation lock."""

    def __init__(self, root, intent, operation):
        key = root / "poll-key"
        if not os.path.lexists(key) or store.private(key).st_size != 32:
            raise UnresolvedRead("missing or invalid polling key")
        self.key = key.read_bytes()
        self.beta = "selector" in intent
        self.body = operation["body"]
        turn = "answer" if self.body["stream"] else "call"
        self.scope = store.digest([intent, operation, turn])
        super().__init__(root, [self.scope, hashlib.sha256(self.key).hexdigest()],
                         name=turn + "-poll")
        self.token = None
        self.binding = responses._poll_binding({"response_id": None}, self.beta, False, None)

    def _restore_frame(self, row):
        if (not isinstance(row, dict) or row.keys() != {"id", "receipt"}
                or not _valid_response_id(row["id"]) or self.rid not in (None, row["id"])):
            raise UnresolvedRead("invalid polling history")
        rid = row["id"]
        try:
            notice = responses.ResponsePending.from_checkpoint(
                row["receipt"], response_id=rid, key=self.key, scope=self.scope)
            _, checks = responses._retrieval(self.body, rid, False, (), None, None)
            binding = responses._poll_binding(checks, self.beta, False, notice)
        except ValueError:
            raise UnresolvedRead("unrelated polling receipt") from None
        _, previous, status = self.binding
        if (self.token == row["receipt"] or (status == "in_progress" and notice.status == "queued")
                or not previous.items() <= binding[1].items()):
            raise UnresolvedRead("inconsistent polling receipts")
        self.rid, self.token, self.binding = rid, row["receipt"], binding

    def plan_restore(self, *, expected_id=..., repair=True):
        # Seven identity fields can each appear once. There is one initial
        # status and at most one change from queued to in_progress.
        if os.path.lexists(self.path) and store.private(self.path).st_size > 16384:
            raise UnresolvedRead("oversized polling history")
        return super().plan_restore(expected_id=expected_id, repair=repair)

    def _tip_value(self, size, digest):
        # The checkpoint is bounded and authenticated. Save it with the
        # proposed tip so a crash before append can be repaired locally.
        return dict(size=size, digest=digest.hex(), id=self.rid, receipt=self.token)

    def _plan_append(self, staged, expected_id):
        row = dict(id=staged.get("id"), receipt=staged.get("receipt"))
        self._restore_frame(row)
        if expected_id is not ... and self.rid != expected_id:
            raise UnresolvedRead("unrelated staged polling ID")
        frame = store.encode(row)
        digest = hashlib.sha256(self.digest + frame).digest()
        size = self.size + len(frame) + 36
        if staged != self._tip_value(size, digest):
            raise UnresolvedRead("invalid staged polling history")

        def publish():
            self._append(len(frame).to_bytes(4, "big") + digest + frame)
            self.size, self.digest = size, digest
            self._publish()

        return publish

    def for_read(self, terminal):
        selectors, previous, status = self.binding
        identity = dict(previous)
        if terminal is not None:
            # A GET can be pending and bypass terminal.verify. Compare the
            # accepted SSE prefix before returning or persisting a notice.
            for key, value in terminal.identity.items():
                if identity.setdefault(key, value) != value:
                    raise UnresolvedRead("polling history disagrees with answer events")
            if terminal.saw_output or terminal.progress in ("starting", "in_progress"):
                if status == "queued":
                    raise UnresolvedRead("polling history regressed after the answer started")
                status = "in_progress"
            elif status is None:
                status = "queued"
        return selectors, identity, status

    def observe(self, notice):
        token = notice.checkpoint(key=self.key, scope=self.scope)
        if self.token != token:
            row = dict(id=notice.response_id, receipt=token)
            self._restore_frame(row)
            self.record(store.encode(row))

    def proof(self):
        return {"poll": self.digest.hex()}


class _AnswerHistory(_AnswerJournal):
    """Bind verified Responses replies before applying the answer policy."""

    def __init__(self, root, operation, version=_RESPONSES_FORMAT):
        self.bind_terminal = version in _RESPONSES_LEDGER
        self.bind_settings = version in _RESPONSES_SETTINGS
        self.legacy = version not in _RESPONSES_HISTORY
        seed = ["answer-history", operation]
        if self.bind_terminal:
            seed.append(version)
        super().__init__(root, seed)

    def prepare(self, rid):
        # Older operations have no evidence for terminal-only fields prior to upgrading.
        if self.legacy and not self.exists():
            self.create()
        self.restore(expected_id=rid)

    def _restore_frame(self, row):
        rid, count, prefix = row["id"], row["count"], row["prefix"]
        if (not _valid_response_id(rid)
                or self.rid not in (None, rid) or type(count) is not int
                or not self.count < count <= 512 or not isinstance(prefix, str)
                or not re.fullmatch("[0-9a-f]{64}", prefix)):
            raise UnresolvedRead("invalid answer history")
        self.rid, self.count, self.prefix = rid, count, prefix

    def observe(self, reply):
        if not reply.get("tools"):
            raise _invalid("missing release function declaration")
        if reply["status"] != "completed":
            _check_lookup_terminal(reply, first_turn=False)
        rid, output = reply["id"], reply.get("output")
        if not isinstance(output, list) or len(output) > 512:
            raise responses.ResponseStreamProtocolError("invalid answer output", rid)
        # A GET can expose fields absent from every received SSE frame.
        # Accept an unchanged prefix followed by new, distinct messages.
        details = []
        if self.bind_terminal:
            details = _answer_ledger(reply)
            details.extend((reply.get("error"), reply.get("incomplete_details")))
        if self.bind_settings:
            details.append(_answer_settings_v6(reply))

        def digest(count):
            return store.digest([reply["status"], output[:count], *details])

        if self.rid is not None and (self.rid != rid or len(output) < self.count
                                     or digest(self.count) != self.prefix):
            raise responses.ResponseStreamProtocolError("answer phase or content changed, or terminal details differ", rid)
        if len(output) > self.count:
            prefix = digest(len(output))
            self.record(store.encode(dict(id=rid, count=len(output), prefix=prefix)))
            self.rid, self.count, self.prefix = rid, len(output), prefix


class _AnswerEvents(_EventLog):
    """Persist verified nonterminal Responses events before the next read."""

    def __init__(self, root, operation, version):
        super().__init__(root / "answer-events", operation, pin_tail=version in _RESPONSES_PINNED_TAIL)

    def replay(self, body, rid, *, create=False):
        prefix = list(self.read())
        if not prefix:
            if rid is not None:
                raise UnresolvedRead("missing Responses creation event")
            return None
        if create:
            raise UnresolvedRead("another process already received this answer")
        terminal = _terminal(body, rid, retrieve=True)
        for event in prefix:
            terminal.accept(responses._recovery_event(event, body, rid))
        if terminal.finish() is not None or not _valid_response_id(terminal.response_id):
            raise UnresolvedRead("invalid Responses answer prefix")
        return terminal

    def read(self):
        for i, frame in enumerate(self.frames()):
            event = chat_client.load_json(frame.decode("utf-8"))
            if (not isinstance(event, dict) or not isinstance(event.get("type"), str)
                    or event["type"] in responses._TERMINALS
                    or (i == 0 and event.get("type") != "response.created")):
                raise UnresolvedRead("invalid saved Responses event")
            yield event


class _ChatEvents(_EventLog):
    """Keep the strongest verified prefix, including across interrupted replays."""

    def __init__(self, root, intent):
        super().__init__(root / "received", intent, pin_tail=intent.get("version") in _CHAT_PINNED_TAIL)
        self.pending = bytearray()
        self.previous = None
        self.replacement = None

    @staticmethod
    def _payload(frame):
        lines = frame.removeprefix(b"\xef\xbb\xbf").splitlines()
        if any(line and not line.startswith(b"data:") for line in lines):
            raise chat_client.ProtocolError("invalid Chat event record")
        return b"\n".join(line[5:].removeprefix(b" ") for line in lines if line)

    @classmethod
    def _diagnostic(cls, frame):
        payload = cls._payload(frame)
        if payload == b"[DONE]":
            return False
        value = chat_client.load_json(payload)
        if not isinstance(value, dict) or "error" not in value:
            return False
        error = value["error"]
        if (set(value) != {"error"} or not responses._stream_diagnostic(error)
                or error.keys() - {"type", "message", "code", "param"}
                or (error.get("type") is not None and not isinstance(error["type"], str))):
            raise chat_client.ProtocolError("invalid Chat stream diagnostic")
        return True

    def prepare(self, body, *, start):
        frames = list(self.frames())
        if not frames:
            return None
        if start:
            raise UnresolvedRead("another process already received this Chat")
        # The line sink runs before dispatch. A native in-band error stops
        # dispatch, so only a terminal diagnostic can be outside the prefix.
        # Verify its original record too, including on pre-existing receipts.
        if self._diagnostic(frames[-1]):
            if len(frames) > 1 and (self._payload(frames[-2]) == b"[DONE]"
                                    or frames[-1].startswith(b"\xef\xbb\xbf")):
                raise chat_client.ProtocolError("unexpected Chat stream diagnostic")
            frames.pop()
        raw = b"".join(frames) or None
        self.previous = chat_client._received_stream(raw, body, None)
        # This log stops at the first error, unlike a buffered raw HTTP body.
        # After removing its one terminal diagnostic none can remain.
        if self.previous is not None and self.previous.diagnostic:
            raise chat_client.ProtocolError("unexpected diagnostic in Chat event history")
        # Even an error-only file has a physical chain. Replace it atomically
        # on the first valid replay chunk, never append with the initial digest.
        self.replacement = bytearray(self.head)
        self.replay = chat_client._Stream()
        self.replay_done = False
        self.model = body["model"]
        return raw

    @staticmethod
    def _partial(state):
        part = state.choices[0]
        identifier, model, created = state.identity
        return chat_client.Completion(identifier, model, part.message(partial=True),
                                      part.finish, state.usage, part.logprobs,
                                      state.moderation, state.moderation_usage,
                                      created, state.service_tier)

    def _extend(self, record):
        # The native replay can change chunk boundaries. A shorter, equal or
        # conflicting replay must never erase any of the previous evidence.
        if self.replay_done:
            raise chat_client.ProtocolError("SSE event after DONE")
        self.replacement.extend(record)
        payload = self._payload(bytes(self.pending))
        if payload == b"[DONE]":
            self.replay_done = True
            return
        self.replay.feed(chat_client._wire_event(payload))
        if set(self.replay.choices) != {0}:
            raise chat_client.ProtocolError("expected one release lookup choice")
        if self.previous is None:
            # A diagnostic by itself pinned no generation. Check the identity
            # before letting this first replay chunk bind future lookups.
            identifier, model, _ = self.replay.identity
            if model != self.model or not _CHAT_GENERATED_ID.fullmatch(identifier):
                raise chat_client.ProtocolError("invalid Chat replay identity")
        try:
            chat_client._check_received_stream(self.previous, self._partial(self.replay))
        except chat_client.ProtocolError:
            # May still be catching up. The terminal is checked independently
            # against the original prefix before it can authorize a read.
            return
        if self.previous is not None:
            try:
                chat_client._check_received_stream(self.replay, self._partial(self.previous))
                return
            except chat_client.ProtocolError:
                pass
        pending = self.path.with_name("received.next")
        if os.path.lexists(pending):
            # A crash before rename leaves the previous file authoritative.
            store.private(pending)
            pending.unlink()
        if self.pin_tail:
            self.replacement[:32] = record[4:36]
        store.write_new(pending, self.replacement)
        os.replace(pending, self.path)
        store.sync(self.path.parent)
        self.previous = None
        self.replacement = None

    def __call__(self, line):
        # ChatClient calls the sink once per line, before dispatch. A heartbeat
        # carries no evidence. A cut inside a frame must not commit that frame.
        if self.size + len(self.pending) + len(line) + 36 > store.MAX_WIRE_BYTES:
            raise UnresolvedRead("Chat event budget exceeded")
        if line.removeprefix(b"\xef\xbb\xbf").startswith(b"data:"):
            self.pending.extend(line)
        if not self.pending or line not in (b"\n", b"\r", b"\r\n"):
            return
        self.record(bytes(self.pending) + line)
        self.pending.clear()

    def _commit(self, record):
        if self.replacement is None:
            self._append(record)
        else:
            self._extend(record)


def _chat_call_trace(root, intent):
    if intent["version"] == "chat-release-v1":
        return None
    # A recovered reply can complete a previous prefix without appending
    # a new frame. Bind the actual durable prefix, not a reconstructed SSE.
    log = _ChatEvents(root, intent)
    for _ in log.frames(for_append=True):
        pass
    return log.digest.hex()


def _chat_turn_fields(turn):
    # Bind optional accounting separately. Earlier prefixes do not necessarily
    # contain the usage or moderation event, even after a successful replay.
    return {key: store.digest(getattr(turn, key))
            for key in ("created", "service_tier", "usage", "moderation", "q4t_moderation_usage")
            if getattr(turn, key) is not None}


def _chat_call_end(root, intent):
    """Reopen a verified first-turn decision under the operation lock."""
    end = root / "call-end"
    if not os.path.lexists(end):
        return
    if (not os.path.lexists(root / "result")
            or any(os.path.lexists(root / name) for name in
                   ("claim", "final", "answer-history", "answer-tip", "answer-tip.next"))):
        raise UnresolvedRead("inconsistent Chat tool decision")
    row = _load(root / "result")
    rid, finish = row.get("completion_id"), row.get("finish_reason")
    if (not isinstance(rid, str) or not _CHAT_GENERATED_ID.fullmatch(rid)
            or finish not in ("stop", "length", "content_filter")
            or row != dict(intent=store.digest(intent), completion_id=rid, finish_reason=finish,
                           received=_chat_call_trace(root, intent))
            or _load(end) != dict(result=store.digest(row))):
        raise UnresolvedRead("unrelated Chat first-turn terminal")
    raise ReleaseLookupError("lookup_refused" if finish == "stop" else "lookup_no_call")


class _ChatAnswerHistory(_AnswerJournal):
    """One complete Chat answer, including an answer that failed the task."""

    identifier = _CHAT_GENERATED_ID

    def __init__(self, root, saved, version):
        # Earlier Chat histories inherited two seeds without a version
        # change. Retain both only for those operations, including v4.
        self.bind_ledger = version == "chat-release-v5"
        seed = ["answer-history", ["chat", saved]]
        self.earlier_head = None if self.bind_ledger else bytes.fromhex(store.digest(seed))
        super().__init__(root, [*seed, version if self.bind_ledger else "responses-release-v5"])
        self.accepted = False

    def _chain_start(self, header):
        if header == self.earlier_head:
            return self.earlier_head
        return super()._chain_start(header)

    def _restore_frame(self, row):
        if (self.rid is not None or not isinstance(row, dict)
                or not isinstance(row.get("id"), str)
                or not self.identifier.fullmatch(row["id"])
                or not isinstance(row.get("answer"), str)
                or not re.fullmatch("[0-9a-f]{64}", row["answer"])
                or type(row.get("accepted")) is not bool):
            raise UnresolvedRead("invalid Chat answer history")
        self.rid, self.prefix, self.accepted = row["id"], row["answer"], row["accepted"]

    def observe(self, answer, accepted):
        if not self.identifier.fullmatch(answer.id):
            raise _invalid("invalid Chat answer ID")
        # Stored metadata can change. Bind the original generation itself.
        generation = [answer.id, answer.model, answer.created,
                      answer.finish_reason, answer.message]
        if self.bind_ledger:
            # The server may relabel stored metadata. Accounting and the
            # original service tier still belong to the same generation.
            generation.append(_answer_ledger(vars(answer), (
                "service_tier", "usage", "moderation", "q4t_moderation_usage", "logprobs")))
        digest = store.digest(generation)
        if self.rid is not None:
            if (self.rid, self.prefix, self.accepted) != (answer.id, digest, accepted):
                raise UnresolvedRead("stored Chat answer changed")
            return
        row = dict(id=answer.id, answer=digest, accepted=accepted)
        self.record(store.encode(row))
        self._restore_frame(row)


def _chat_identity(api):
    _check_static_client(api)
    base = str(api.base_url)
    if (not base.endswith("/v1/") or getattr(api, "organization", None) is not None
            or getattr(api, "project", None) is not None):
        raise ValueError("expected a /v1 Chat endpoint and an unscoped static key")
    return dict(base_url=base, api_key=api.api_key)


async def _chat_transfer(api, request, exchange):
    # Keep all nonstandard fields, including q4t_replay_only, on both turns.
    body = dict(request["body"])
    send = api.chat.completions.with_streaming_response.create
    async with send(model=body.pop("model"), messages=body.pop("messages"),
                    stream=body.pop("stream"), extra_body=body,
                    extra_headers={"Idempotency-Key": request["key"]}) as wire:
        if getattr(wire.http_response, "history", ()):
            raise _invalid("unexpected redirect on release lookup")
        ack = await exchange(dict(status_code=wire.status_code, headers=dict(wire.headers)))
        async for data in wire.iter_bytes():
            for offset in range(0, len(data), 32768):
                if ack.get("ready") is not True:
                    raise ValueError("missing release lookup acknowledgement")
                chunk = base64.b64encode(data[offset:offset + 32768]).decode("ascii")
                ack = await exchange(dict(chunk=chunk))
        if ack.get("ready") is not True:
            raise ValueError("missing release lookup acknowledgement")
        return await exchange(dict(end=True))


async def _chat_drive(api, command):
    """Use the same local peer as Node, leaving HTTP with AsyncOpenAI."""
    if not inspect.iscoroutinefunction(getattr(api, "request", None)):
        raise TypeError("use an async SDK client")
    identity = _chat_identity(api)
    client = responses._recovery_client(api)
    if _chat_identity(client) != identity:
        raise _invalid("unexpected Chat request identity")
    first = store.encode(dict(command, chat=True, identity=identity)) + b"\n"
    if len(first) > store.MAX_WIRE_BYTES:
        raise ValueError("oversized release settings")
    worker = Path(__file__).resolve().parent / "js" / "response_project_store.py"
    child = await asyncio.create_subprocess_exec(
        sys.executable, "-IB", str(worker), stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL,
        limit=store.MAX_WIRE_BYTES, env={"PATH": os.defpath, "PYTHONUTF8": "1"})

    def check_scope():
        if _chat_identity(api) != identity or _chat_identity(client) != identity:
            raise ValueError("SDK scope changed during Chat lookup")

    async def exchange(packet=None):
        check_scope()
        data = first if packet is None else store.encode(packet) + b"\n"
        if len(data) > store.MAX_WIRE_BYTES:
            raise ValueError("oversized release lookup packet")
        child.stdin.write(data)
        await child.stdin.drain()
        line = await child.stdout.readline()
        if not line:
            raise RuntimeError("project store stopped before acknowledgement")
        item = json.loads(line)
        if "error" in item:
            raise _lookup_failure(item.get("code"))
        return item

    try:
        item = await exchange()
        while "request" in item:
            check_scope()
            request = item["request"]
            async with asyncio.timeout(request["timeout"]):
                item = await _chat_transfer(client, request, exchange)
    finally:
        # Closing without an end frame abandons an interrupted HTTP body.
        # Wait out any in-flight local commit, even on repeated cancellation.
        child.stdin.close()
        await _finish_local(asyncio.create_task(child.wait()))
    check_scope()
    return item["proof"]


class ChatReleaseLookup:
    """Two stored Chat turns with explicit restart and one local read at most.

    The caller owns a private directory per operation. An interrupted POST
    only permits lookup. The process that commits the tool result is the
    only one allowed to initiate the answer POST. Keep structured unchanged
    on resume. It selects a strict JSON answer after the streaming tool turn.
    """

    def __init__(self, directory, api, *, tenant, model, record, sha256, structured=False):
        if type(structured) is not bool:
            raise ValueError("expected a boolean structured answer selector")
        self._structured = structured
        self.root = store.local(directory)
        self.api = api
        self._tenant = tenant
        self.tenant = _scope(tenant)
        self.source = dict(record=record, sha256=sha256)
        self.tool = _release_tool(model, record, sha256)
        self.model = model

    def _scope(self, api=None, *, version=_CHAT_FORMAT):
        # An API key rotation requires explicit reconciliation. Persist only
        # the digest, never the authorization value.
        if api is None:
            api = self.api
        binding = [str(self.root), api.base, self.tenant, api.api_key, self.model, self.source]
        if version in _CHAT_PINNED_TAIL:
            binding.append(version)
        if self._structured:
            binding.append("answer=json_schema")
        return store.digest(binding)

    def _check_identity(self, intent):
        if intent["scope"] != self._scope(version=intent["version"]):
            raise _invalid("Chat lookup identity changed")

    def _request(self, intent, *, create, **options):
        # Snapshot the ChatClient endpoint and key before checking them. A
        # rotation during the request must not redirect the next request or
        # allow a different caller to claim a result.
        client = copy(self.api)
        if intent["scope"] != self._scope(client, version=intent["version"]):
            raise _invalid("Chat lookup identity changed")
        send = client.create_stored_completion if create else client.recover_stored_completion
        answer = send(**options)
        self._check_identity(intent)
        return answer

    def _check_format(self, capabilities):
        if not self._structured:
            return
        caps = capabilities.get("structured_output") if isinstance(capabilities, dict) else None
        formats = caps.get("response_format") if isinstance(caps, dict) else None
        if not isinstance(formats, list) or "json_schema" not in formats or caps.get("available") is not True:
            raise ValueError("Chat release lookup requires JSON Schema support")

    def _first(self):
        return dict(model=self.model, temperature=0, seed=42, max_tokens=128,
                    chat_template_kwargs=dict(enable_thinking=False), store=True, stream=True,
                    stream_options=dict(include_usage=True, include_obfuscation=False),
                    messages=[dict(role="system", content="Call read_release_record with {} "
                                   "to obtain the real revision."),
                              dict(role="user", content="Please look up the actual device "
                                   "publication revision now.")],
                    tools=[dict(type="function", function=self.tool)],
                    tool_choice=dict(type="function", function=dict(name=self.tool["name"])),
                    parallel_tool_calls=False)

    def start(self, *, capabilities):
        job = secrets.token_hex(16)
        intent = dict(version=_CHAT_FORMAT, scope=self._scope(), **self.source,
                      call=dict(body=self._first(), key=job + "-call"), answer_key=job + "-answer")
        if self._structured:
            self._check_format(capabilities)
            intent["answer_format"] = "json_schema"
        chat_client._check_creation_receipt(intent["call"]["body"], intent["call"]["key"],
                                            capabilities, None)
        self.root.mkdir(mode=0o700)
        store.private(self.root, True)
        store.sync(self.root.parent)
        _ChatEvents(self.root, intent).create()
        _save(self.root / "intent", intent)
        return self._run(capabilities, start=True)

    def resume(self, *, capabilities=None):
        """Check a local proof only, or pass capabilities to resume the turns."""
        return self._run(capabilities, start=False)

    async def start_async(self, *, capabilities):
        """Use an AsyncOpenAI client to start a new Chat operation once."""
        return await self._drive_async(capabilities, start=True)

    async def resume_async(self, *, capabilities=None):
        """Check a local proof only, or pass capabilities to recover in place."""
        return await self._drive_async(capabilities, start=False)

    async def _drive_async(self, capabilities, *, start):
        settings = dict(tenant=self._tenant, model=self.model, structured=self._structured, **self.source)
        return await _chat_drive(self.api, dict(directory=str(self.root), settings=settings,
                                                capabilities=capabilities, start=start))

    def _run(self, capabilities, *, start):
        root = store.local(self.root)
        store.private(root, True)
        with store.lock(root / "intent"):
            intent = _load(root / "intent")
            version = intent.get("version")
            if (version not in ("chat-release-v1", "chat-release-v2", *_CHAT_HISTORY)
                    or intent["scope"] != self._scope(version=version)
                    or (self._structured and (version not in _CHAT_HISTORY or
                                              intent.get("answer_format") != "json_schema"))
                    or (not self._structured and "answer_format" in intent)
                    or intent["record"] != self.source["record"] or intent["sha256"] != self.source["sha256"]
                    or store.digest(intent["call"]["body"]) != store.digest(self._first())
                    or not re.fullmatch("[0-9a-f]{32}-call", intent["call"]["key"])
                    or intent["answer_key"] != intent["call"]["key"][:-5] + "-answer"):
                raise _invalid("unrelated Chat operation")
            _chat_call_end(root, intent)
            claim, result, final = (root / name for name in ("claim", "result", "final"))
            if os.path.lexists(claim):
                binding = _load(claim)
                if binding.get("intent") != store.digest(intent):
                    raise _invalid("unrelated Chat tool claim")
                if not os.path.lexists(result):
                    raise UnresolvedRead("interrupted read requires reconciliation")
                saved = _load(result)
                self._check_tool_history(root, intent, binding, saved)
                history = _ChatAnswerHistory(root, saved, version)
                if os.path.lexists(final):
                    receipt = _load(final)
                    proof = receipt.get("answer")
                    if not isinstance(proof, dict):
                        raise _invalid("missing Chat answer proof")
                    rid = proof.get("completion_id")
                    if not isinstance(rid, str) or not history.identifier.fullmatch(rid):
                        raise _invalid("invalid Chat answer ID")
                    expected = self._proof(rid, binding, saved["source"])
                    if (receipt["result"] != store.digest(saved) or rid == binding["completion_id"]
                            or store.digest(proof) != store.digest(expected)):
                        raise _invalid("unrelated Chat answer")
                    if version in _CHAT_HISTORY or "history" in receipt or history.exists():
                        history.restore(repair=capabilities is not None)
                        if (not history.accepted or history.rid != rid
                                or history.digest.hex() != receipt.get("history")):
                            raise UnresolvedRead("unrelated final Chat answer history")
                    self._check_identity(intent)
                    return expected
                # Even preparing an answer lookup can publish a reserved tip
                # or initialize the journal of a legacy operation.
                if capabilities is None:
                    raise ReleaseLookupError("lookup_no_proof")
                if version not in _CHAT_HISTORY and not history.exists():
                    # No complete answer was recorded by the legacy reader.
                    history.create()
                create_answer = False
            else:
                if any(os.path.lexists(p) for p in (result, final, root / "answer-history",
                                                   root / "answer-tip", root / "answer-tip.next")):
                    raise UnresolvedRead("Chat receipt missing its claim")
                if capabilities is None:
                    raise ReleaseLookupError("lookup_no_proof")
                # A fresh answer may still need to be created. Existing
                # results and local proofs require no new generation.
                self._check_format(capabilities)
                options = {}
                if version != "chat-release-v1":
                    events = _ChatEvents(root, intent)
                    options["sink"] = events
                    if received := events.prepare(intent["call"]["body"], start=start):
                        options["received_sse"] = received
                turn = self._request(intent, create=start, capabilities=capabilities, **intent["call"], **options)
                binding = self._claim(intent, turn)
                _save(claim, binding)
                source = _read_revision(intent)
                follow = self._followup(intent["call"]["body"], turn, binding["call_id"], source)
                saved = dict(claim=store.digest(binding), source=source, body=follow)
                history = _ChatAnswerHistory(root, saved, version)
                history.create()
                _save(result, saved)
                create_answer = True
            history.restore()
            answer = self._request(intent, create=create_answer, body=saved["body"],
                                   key=intent["answer_key"], capabilities=capabilities)
            revision = saved["source"]["publication_revision"]
            refused = answer.message.get("refusal") is not None
            complete = answer.id != binding["completion_id"] and answer.finish_reason == "stop"
            accepted = complete and not refused and self._matches(answer.message.get("content"), revision)
            history.observe(answer, accepted)
            if not complete:
                raise _invalid("invalid answer for the pinned publication")
            if refused:
                raise ReleaseLookupError("lookup_refused", "Chat release lookup refused")
            if not accepted:
                raise ReleaseLookupError("lookup_mismatch")
            proof = self._proof(answer.id, binding, saved["source"])
            self._check_identity(intent)
            _save(final, dict(result=store.digest(saved), answer=proof, history=history.digest.hex()))
            return proof

    @staticmethod
    def _proof(identifier, binding, source):
        return dict(completion_id=identifier, call_id=binding["call_id"], **source)

    def _claim(self, intent, turn):
        calls = turn.message.get("tool_calls") or []
        if (turn.message.get("function_call") is not None
                or (calls and (len(calls) != 1 or calls[0]["type"] != "function"
                               or calls[0]["function"]["name"] != self.tool["name"]))):
            raise _invalid("unexpected release tool or arguments")
        # Only _request's complete, identity-checked reply can end the
        # operation. A captured finish chunk or [DONE] alone is insufficient.
        finish = turn.finish_reason
        if finish in ("length", "content_filter") or (
                finish == "stop" and turn.message.get("refusal") is not None):
            row = dict(intent=store.digest(intent), completion_id=turn.id, finish_reason=finish,
                       received=_chat_call_trace(self.root, intent))
            # Older readers also stop on a result without a tool claim.
            # An interruption between the two writes requires reconciliation.
            _save(self.root / "result", row)
            _save(self.root / "call-end", dict(result=store.digest(row)))
            raise ReleaseLookupError("lookup_refused" if finish == "stop" else "lookup_no_call")
        if (finish != "tool_calls" or not calls
                or chat_client.load_json(calls[0]["function"]["arguments"]) != {}):
            raise _invalid("unexpected release tool or arguments")
        return dict(intent=store.digest(intent), completion_id=turn.id,
                    call_id=calls[0]["id"], message=store.digest(turn.message),
                    fields=_chat_turn_fields(turn))

    def _check_tool_history(self, root, intent, binding, saved):
        """Reconcile the captured tool turn before any lookup or offline answer."""
        rid = binding.get("completion_id")
        source = _checked_source(saved, intent)
        body = saved.get("body")
        messages = body.get("messages") if isinstance(body, dict) else None
        first = intent["call"]["body"]
        if (not isinstance(rid, str) or not _CHAT_GENERATED_ID.fullmatch(rid)
                or saved.get("claim") != store.digest(binding)
                or not isinstance(messages, list) or len(messages) != len(first["messages"]) + 3):
            raise _invalid("unrelated Chat tool result")

        # v1 has no captured stream. Older readers did not require v2/v3
        # stream files for completed claims. Check them whenever available.
        state = None
        events = _ChatEvents(root, intent)
        if intent["version"] in _CHAT_PINNED_TAIL or os.path.lexists(events.path):
            if not events.prepare(first, start=False) and intent["version"] in _CHAT_PINNED_TAIL:
                raise UnresolvedRead("missing claimed Chat tool stream")
            state = events.previous

        # The complete assistant turn is saved in the follow-up. For a
        # finished stream use its original message before history projection.
        if state and state.finish and state.choices[0].finish != "tool_calls":
            raise _invalid("unexpected claimed Chat finish")
        message = state.choices[0].message() if state and state.finish else messages[-3]
        turn = chat_client._completion(rid, self.model, message, "tool_calls", None)
        if (binding.get("message") != store.digest(turn.message)
                or len(turn.message["tool_calls"]) != 1
                or turn.message["tool_calls"][0]["id"] != binding.get("call_id")
                or turn.message["tool_calls"][0]["type"] != "function"
                or turn.message["tool_calls"][0]["function"]["name"] != self.tool["name"]
                or chat_client.load_json(turn.message["tool_calls"][0]["function"]["arguments"]) != {}):
            raise _invalid("unrelated Chat tool message")
        if state is not None:
            seen = events._partial(state)
            if "fields" in binding:
                fields = binding["fields"]
                observed = _chat_turn_fields(seen)
                # Creation time belongs to the first chunk's identity. The
                # remaining fields can arrive later, up to the usage event.
                if (not isinstance(fields, dict)
                        or ("created" in fields) != ("created" in observed)
                        or not observed.items() <= fields.items()
                        or (state.usage is not None and observed != fields)):
                    raise _invalid("unrelated Chat tool accounting")
            # The older claim binds only the ID and message. Match the
            # actual argument prefix without requiring equal wire chunks.
            expected = replace(seen, id=rid, model=self.model, message=turn.message,
                               finish_reason="tool_calls")
            chat_client.validate_output_receipts(first, expected)
            chat_client._check_received_stream(state, expected)
        follow = self._followup(first, turn, binding["call_id"], source)
        if store.encode(body) != store.encode(follow):
            raise _invalid("unrelated Chat follow-up")

    def _matches(self, content, revision):
        if not self._structured:
            return content == str(revision)
        if not isinstance(content, str):
            return False
        parsed = chat_client.load_json(content, exact_numbers=True)
        # A float can round-trip its JSON spelling yet compare equal to a
        # different integer in Python. Compare the decimal values on the wire.
        return chat_client.same_json_value(parsed, {"publication_revision": revision})

    def _followup(self, body, turn, call_id, source):
        value = json.dumps(dict(publication_revision=source["publication_revision"]))
        messages = chat_client.append_tool_results(body["messages"], turn, {call_id: value})
        instruction = ("Return the publication_revision integer from the tool result in the requested JSON object."
                       if self._structured else
                       "Reply with only the numeric publication_revision from the returned tool result.")
        messages.append(dict(role="user", content=instruction))
        follow = dict(body, messages=messages, stream=False, tool_choice="none")
        del follow["stream_options"]
        return (chat_client.with_json_schema(follow, _release_schema(), name="release")
                if self._structured else follow)

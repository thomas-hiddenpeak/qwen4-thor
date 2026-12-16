"""Recover a two-turn release lookup from a private, per-operation directory.

The application owns the directory, scope (endpoint and tenant), and approved
record. Send each creation once. After an interruption use only the lookup
client with the saved body and key. Never dispatch unverified stream deltas.
"""
import hashlib
import json
import os
from pathlib import Path
import re
import secrets

from tools.examples.project_records import ProjectRecords
from tools.project_tasks import store
from tools.serve_responses.stream_client import response_client_calls


class UnresolvedRead(RuntimeError):
    """A previous process claimed the read but left no usable result."""


def _save(path, value):
    store.write_new(path, store.encode(dict(value=value, sha256=store.digest(value))))


def _load(path):
    if store.private(path).st_size > 65536:
        raise ValueError("oversized lookup receipt")
    data = path.read_bytes()
    value = json.loads(data)["value"]
    if data != store.encode(dict(value=value, sha256=store.digest(value))):
        raise ValueError("invalid lookup receipt")
    return value


def _scope(scope):
    if not isinstance(scope, str) or not 1 <= len(scope) <= 1024:
        raise ValueError("expected a trusted endpoint and tenant scope")
    return store.digest(scope)


def prepare(directory, *, scope, model, record, sha256):
    """Persist both keys and the first body before starting a new operation."""
    if (not isinstance(model, str) or not 1 <= len(model) <= 256
            or not re.fullmatch(r"docs/evidence/[A-Za-z0-9_-]+/issued\.json", record)
            or not re.fullmatch("[0-9a-f]{64}", sha256)):
        raise ValueError("expected a model and a pinned public issuance record")
    job = secrets.token_hex(16)
    tool = dict(type="function", name="read_release_record", strict=True,
                description="Read the device publication revision.",
                parameters=dict(type="object", properties={}, required=[],
                                additionalProperties=False))
    body = dict(model=model, temperature=0, reasoning=dict(effort="none"),
                max_output_tokens=128, store=True, background=True, stream=False,
                metadata=dict(job=job, turn="call"), tools=[tool],
                parallel_tool_calls=False,
                tool_choice=dict(type="function", name=tool["name"]),
                instructions="Call read_release_record with {} to obtain the real revision.",
                input="Please look up the actual device publication revision now.")
    intent = dict(version=1, scope=_scope(scope), record=record, sha256=sha256,
                  call=dict(key=job + "-call", body=body), answer_key=job + "-answer")
    root = store.local(directory)
    root.mkdir(mode=0o700)
    store.private(root, True)
    store.sync(root.parent)
    _save(root / "intent", intent)
    return intent["call"]


def _intent(directory, scope):
    root = store.local(directory)
    store.private(root, True)
    intent = _load(root / "intent")
    if intent["version"] != 1 or intent["scope"] != _scope(scope):
        raise ValueError("wrong lookup version or scope")
    return root, intent


def original(directory, *, scope):
    """Return the original creation for receipt lookup, never automatic resend."""
    return _intent(directory, scope)[1]["call"]


def _binding(intent, resource):
    body = intent["call"]["body"]
    if (resource.get("store") is not True or resource.get("background") is not True
            or resource.get("metadata") != body["metadata"]
            or not re.fullmatch(r"resp_[A-Za-z0-9_-]{1,123}", resource.get("id", ""))):
        raise ValueError("unrelated stored operation")
    calls = response_client_calls(resource, request=body)
    if len(calls) != 1:
        raise ValueError("expected one completed release lookup")
    call = calls[0]
    if (call["type"] != "function_call" or call["name"] != "read_release_record"
            or not isinstance(call["arguments"], str)
            or json.loads(call["arguments"]) != {}
            or not isinstance(call["call_id"], str) or not call["call_id"]):
        raise ValueError("unexpected release tool or arguments")
    return dict(intent=store.digest(intent), response_id=resource["id"],
                call_id=call["call_id"], arguments=store.digest(call["arguments"]))


def _read_revision(intent):
    # This example accepts the published three-line header only. Refuse a
    # changed file or layout instead of supplying a guessed revision.
    source = ProjectRecords(store.ROOT).read(dict(
        path=intent["record"], start_line=4, line_count=3))["source"]
    match = re.fullmatch(r'4:\s*"publication": \{\n5:\s*"status": "PASS",'
                         r'\n6:\s*"publication_revision": ([1-9][0-9]*),',
                         source["text"])
    if source["truncated"] or source["sha256"] != intent["sha256"] or not match:
        raise ValueError("issuance record changed or malformed")
    return dict(publication_revision=int(match[1]), citation=source["citation"],
                sha256=source["sha256"])


def answer_request(directory, *, scope, resource):
    """Accept a recovered completed JSON resource, then read at most once.

    Returns (saved creation, source proof, executed_now). Only the process
    reporting executed_now may initiate the second creation. All other callers
    must look up its receipt, even if a network send cannot be confirmed.
    """
    root, intent = _intent(directory, scope)
    binding = _binding(intent, resource)
    claim, result = root / "claim", root / "result"
    with store.lock(root / "intent"):
        if os.path.lexists(claim):
            if _load(claim) != binding:
                raise ValueError("different call already claimed this operation")
            if not os.path.lexists(result):
                raise UnresolvedRead("inspect the interrupted read before continuing")
            saved = _load(result)
            if saved["binding"] != binding:
                raise ValueError("unrelated release lookup result")
            return saved["answer"], saved["source"], False
        if os.path.lexists(result):
            raise UnresolvedRead("result without a claim")
        _save(claim, binding)
        source = _read_revision(intent)
        revision = json.dumps(dict(publication_revision=source["publication_revision"]))
        first = intent["call"]["body"]
        followup = dict(first, stream=True, stream_options=dict(include_obfuscation=False),
                        previous_response_id=binding["response_id"], tool_choice="none",
                        metadata=dict(first["metadata"], turn="answer"),
                        instructions="Respond with only the numeric publication_revision "
                                     "from the returned tool result.",
                        input=[dict(type="function_call_output", call_id=binding["call_id"],
                                    output=revision)])
        answer = dict(body=followup, key=intent["answer_key"])
        _save(result, dict(binding=binding, answer=answer, source=source))
        return answer, source, True

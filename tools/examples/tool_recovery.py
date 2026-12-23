"""Read-only recovery planning for the versioned tool demo journal.

Never sends requests, cancels, dispatches tools, or repairs the input journal.
Use only on a stopped run. An unknown outcome always needs reconciliation.
"""
import argparse
from contextlib import contextmanager
from dataclasses import asdict
import fcntl
from hashlib import sha256
import io
from itertools import islice
import json
import os
from pathlib import Path
import tempfile

from chat_client import (
    CustomToolInvocation, MultiCompletion, ToolInvocation,
    _annotations, _arguments, _invocation_calls, _omit_empty_legacy_calls,
    append_final, append_tool_errors, append_tool_results,
    completion_matches_receipt, dump_json, load_json, read_json, read_sse,
    require, same_json_value, stream_requires_usage, supported_receipt_version, tool_result_content,
    validate_capabilities, validate_choice_count, validate_output_receipts,
    request_credentials, request_timeout_ms, validate_tool_selection,
)


ROOT = Path(__file__).resolve().parents[2]
MAX_FILE_BYTES = 32 * 1024 * 1024
MAX_JOURNAL_BYTES = 128 * 1024 * 1024


def choice_receipt(completion, wire, index):
    """Build the writer's explicit selection before planning or committing a turn."""
    require(isinstance(completion, MultiCompletion) and type(index) is int and
            0 <= index < len(completion.choices), "invalid saved choice index")
    return dict(request_id=completion.id, wire_sha256=sha256(wire).hexdigest(),
                index=index)


def _checked_reply(request, wire, require_usage, rejected):
    source = io.BytesIO(wire)
    completion = (read_sse(source, require_usage=require_usage, preserve_tool_arguments=rejected)
                  if request["stream"] else read_json(source, preserve_tool_arguments=rejected))
    validate_choice_count(request, completion)
    validate_output_receipts(request, completion)
    validate_tool_selection(request, completion, preserve_tool_arguments=rejected)
    require(completion.id == request.get("request_id") and
            completion.model == request.get("model"),
            "saved response identity mismatch")
    return completion


def _rejection(request_wire, wire, selected, index, errors):
    # Use the same call order, dialect, ID and result checks as live feedback.
    # No argument string is converted into an executable invocation here.
    batch = append_tool_errors([], selected, errors)
    feedback = {c["id"]: row["content"] for c, row in zip(
        _invocation_calls(batch[0]), batch[1:], strict=True)}
    decision = dict(kind="rejected-before-dispatch-v1", request_id=selected.id,
                    request_sha256=sha256(request_wire).hexdigest(),
                    wire_sha256=sha256(wire).hexdigest(), choice_index=index, errors=feedback)
    encoded = dump_json(decision, max_bytes=MAX_FILE_BYTES).encode()
    return dict(decision, decision_sha256=sha256(encoded).hexdigest())


def rejection_receipt(request_wire, wire, errors, *, index=None):
    """Build a rejection for the exclusive plan slot before any tool starts.

    Supply the request file bytes and response wire bytes as persisted. For
    multiple choices also persist the matching choice_receipt before the plan.
    A writer must publish this with save_receipt instead of an execution plan.
    """
    require(all(isinstance(b, bytes) and len(b) <= MAX_FILE_BYTES for b in (request_wire, wire)),
            "invalid request or response bytes")
    request = load_json(request_wire, exact_numbers=True)
    require(isinstance(request, dict) and request.get("parse_response") is True and
            type(request.get("stream")) is bool, "invalid tool rejection request")
    request_credentials(request, required=True)
    reply = _checked_reply(request, wire, stream_requires_usage(request), True)
    if isinstance(reply, MultiCompletion):
        selected = reply.select(index, preserve_tool_arguments=True)
    else:
        require(index is None, "unexpected choice on a single completion")
        selected, index = reply, 0
    return _rejection(request_wire, wire, selected, index, errors)


def save_receipt(path, value):
    """Publish complete JSON without replacement, durable before side effects."""
    path = Path(path)
    try:
        encoded = json.dumps(value, ensure_ascii=False, allow_nan=False, indent=2)
    except (TypeError, ValueError):
        # Decimal and long integer arguments need an unquoted JSON number.
        encoded = dump_json(value, max_bytes=MAX_FILE_BYTES)
    payload = (encoded + "\n").encode("utf-8")
    require(len(payload) <= MAX_FILE_BYTES, "receipt exceeds byte budget")
    fd, name = tempfile.mkstemp(prefix=".receipt-", dir=path.parent)
    temporary = Path(name)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(payload)
            stream.flush()
            os.fsync(stream.fileno())
        os.link(temporary, path)  # Atomic no-replace publication, same directory.
        directory_fd = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(directory_fd)
            temporary.unlink()
            os.fsync(directory_fd)
        finally:
            os.close(directory_fd)
    finally:
        temporary.unlink(missing_ok=True)


@contextmanager
def journal_lock(directory, *, create=False):
    flags = os.O_NOFOLLOW | (os.O_RDWR | os.O_CREAT | os.O_EXCL
                            if create else os.O_RDONLY)
    fd = os.open(Path(directory) / ".journal.lock", flags, 0o600)
    try:
        fcntl.flock(fd, (fcntl.LOCK_EX if create else fcntl.LOCK_SH) |
                    fcntl.LOCK_NB)
        yield
    finally:
        os.close(fd)


def _history(messages):
    # Older writers kept [] alongside a legacy call. Normalize only decoded
    # history copies. The raw response and its receipt must still match exactly.
    if isinstance(messages, list):
        for message in messages:
            if not isinstance(message, dict):
                continue
            # Earlier turns can precede the journal's first response receipt.
            if message.get("annotations") is not None:
                require(message.get("role") == "assistant", "citations require an assistant")
                _annotations(message["annotations"], message.get("content"))
            if message.get("role") == "assistant":
                _omit_empty_legacy_calls(message)
    return messages


def _inspect(directory):
    paths = list(islice(directory.iterdir(), 257))
    require(len(paths) <= 256, "too many journal files")
    files, total = {}, 0
    for path in paths:
        require(not path.is_symlink() and path.is_file(),
                "journal entries must be regular local files")
        size = path.stat().st_size
        total += size
        require(size <= MAX_FILE_BYTES and total <= MAX_JOURNAL_BYTES,
                "journal byte budget exceeded")
        files[path.name] = path
    seen = {".journal.lock"}

    def read(name, required=False, raw=False, *, exact_numbers=False):
        if name not in files:
            require(not required, "missing receipt: " + name)
            return None
        seen.add(name)
        data = files[name].read_bytes()
        if raw:
            return data
        value = load_json(data, exact_numbers=exact_numbers)
        # None means absent, never a present but invalid JSON receipt.
        require(value is not None, "null receipt: " + name)
        return value

    start = read("run-started.json", True, exact_numbers=True)
    require(isinstance(start, dict) and
            supported_receipt_version(start.get("journal_version")),
            "unversioned journals cannot prove recovery boundaries")
    history = _history(start.get("initial_messages"))
    require(isinstance(history, list) and history, "missing initial history")
    limit, tool_limit = start.get("max_requests"), start.get("max_tool_calls")
    require(type(limit) is int and 1 <= limit <= 8 and
            type(tool_limit) is int and 1 <= tool_limit <= 32,
            "invalid journal budgets")
    caps = read("capabilities.json")
    if caps is not None:
        validate_capabilities(caps, start.get("model"))
    failure = read("failed.json")
    require(failure is None or (isinstance(failure, dict) and
            failure.get("automatic_retry") is False), "invalid failure receipt")
    completed_tools = attempted_tools = rejected_tools = requests = 0
    request_ids, cancel_tokens = set(), set()

    def finish(state, action, *, pending=None, results=None, batch=None):
        require(set(files) <= seen, "unexpected or out-of-order journal files: " +
                ", ".join(sorted(set(files) - seen)))
        report = dict(state=state, next_action=action, automatic_retry=False,
            requests=requests, completed_tool_calls=completed_tools,
            attempted_tool_calls=attempted_tools,
            remaining_requests=limit - requests,
            remaining_tool_calls=tool_limit - attempted_tools,
            messages=history, pending_tool_calls=pending or [],
            known_results=results or {},
            cancellation_note="202 accepts cancellation only; 404 does not "
                              "prove no execution. Never reuse request IDs.")
        if batch is not None:
            report["incomplete_tool_batch"] = batch
        if rejected_tools:
            report["rejected_tool_calls"] = rejected_tools
        return report

    for turn in range(limit):
        label = f"round-{turn:02d}"
        request_wire = read(label + "-request.json", raw=True)
        if request_wire is None:
            return finish("READY_TO_REQUEST", "Recheck capabilities, then use "
                "a fresh request ID/cancel token with the saved full history.")
        request = load_json(request_wire, exact_numbers=True)
        require(request is not None, "null receipt: " + label + "-request.json")
        require(caps is not None and isinstance(request, dict) and
                same_json_value(_history(request.get("messages")), history) and
                request.get("model") == start.get("model") and
                request.get("parse_response") is True and
                type(request.get("stream")) is bool,
                "request does not match committed history/capabilities")
        # Journal writers persist an explicit mode. A plausible JSON response
        # cannot authorize a tool for a request with incompatible SSE options.
        require_usage = stream_requires_usage(request)
        if "request_timeout_ms" in request:
            request_timeout_ms(request["request_timeout_ms"])
        identifier, token = request_credentials(request, required=True)
        require(identifier not in request_ids and token not in cancel_tokens,
                "invalid/reused request credentials")
        request_ids.add(identifier)
        cancel_tokens.add(token)
        submitted = read(label + "-submitted.json")
        wire = read(label + "-wire.bin", raw=True)
        response = read(label + "-response.json")
        if submitted is None:
            require(wire is None and response is None,
                    "response exists without submission receipt")
            return finish("REQUEST_NOT_SUBMITTED", "Recheck capabilities and "
                "create a new request with fresh credentials; do not reuse it.")
        require(submitted == {"request_id": request.get("request_id")},
                "submission identity mismatch")
        requests += 1
        if response is None:
            return finish("REQUEST_OUTCOME_UNKNOWN", "Keep the wire and request "
                "receipt; reconcile or explicitly cancel using original "
                "credentials. Do not commit partial text or execute tools.")
        require(isinstance(response, dict) and wire is not None,
                "response receipt requires raw wire")
        plan = read(label + "-plan.json", exact_numbers=True)
        rejected = isinstance(plan, dict) and plan.get("kind") == "rejected-before-dispatch-v1"
        completion = _checked_reply(request, wire, require_usage, rejected)
        require(completion_matches_receipt(completion, response, start["journal_version"]),
                "wire/receipt mismatch")
        choice_index = 0
        if isinstance(completion, MultiCompletion):
            choice = read(label + "-choice.json", exact_numbers=True)
            if choice is None:
                require(plan is None, "tool plan without a saved choice")
                return dict(finish("CHOICE_REQUIRED", "Review the saved choices. "
                    "Persist one explicit selection before planning or committing "
                    "this turn. Do not resubmit the request."),
                    choice_count=len(completion.choices))
            require(isinstance(choice, dict) and
                    choice == choice_receipt(completion, wire, choice.get("index")),
                    "choice does not match saved response")
            choice_index = choice["index"]
            completion = completion.select(choice_index, preserve_tool_arguments=rejected)
        saved_history = _history(read(label + "-history.json", exact_numbers=True))
        if plan is not None:
            require(completion.finish_reason in ("tool_calls", "function_call"),
                    "unexpected plan for a non-tool response")
        if rejected:
            # The plan path is exclusive. A start or result in this round
            # contradicts rejection, even when the saved history looks valid.
            require(not any(name.startswith(label + "-tool-") for name in files),
                    "rejected batch has execution records")
            expected = _rejection(request_wire, wire, completion, choice_index, plan.get("errors"))
            require(type(plan.get("choice_index")) is int and same_json_value(plan, expected),
                    "tool rejection receipt mismatch")
            history = append_tool_errors(history, completion, expected["errors"])
            require(saved_history is None or same_json_value(saved_history, history),
                    "tool rejection history mismatch")
            rejected_tools += len(expected["errors"])
            continue
        if completion.finish_reason == "content_filter":
            require(saved_history is None, "filtered turn was committed")
            return finish("CONTENT_FILTERED", "The response was filtered. Keep "
                "the last committed history and review the saved report; do "
                "not execute tools or automatically retry the request.")
        if completion.finish_reason == "length":
            require(saved_history is None, "truncated turn was committed")
            return finish("LENGTH_LIMIT", "Keep the last committed history; "
                "explicitly choose a new bounded request. Never execute "
                "tool calls from a length-limited turn.")
        if completion.finish_reason == "stop":
            history = append_final(history, completion)
            require(saved_history is None or same_json_value(saved_history, history),
                    "final history mismatch")
            completed = read("completed.json", exact_numbers=True)
            if completed is not None:
                if isinstance(completed, dict):
                    _history(completed.get("messages"))
                require(saved_history is not None and same_json_value(completed, dict(
                    requests=requests, tool_calls=completed_tools,
                    messages=history)), "completion receipt mismatch")
            return finish("COMPLETED" if completed else "FINAL_RESPONSE_SAVED",
                          "No replay needed. Task success requires its own "
                          "business check, separate from protocol completion.")
        invocations = [asdict(CustomToolInvocation(call["id"], call["custom"]["name"],
            call["custom"]["input"]) if call["type"] == "custom" else
            ToolInvocation(call["id"], call["function"]["name"],
                _arguments(call["function"]["arguments"])))
            for call in _invocation_calls(completion.message)]
        require(plan is None or same_json_value(plan, invocations), "tool plan mismatch")
        results, pending, unknown = {}, [], set()
        for index, invocation in enumerate(invocations):
            tool_label = f"{label}-tool-{index:03d}"
            started = read(tool_label + "-started.json", exact_numbers=True)
            result = read(tool_label + "-result.json")
            require(started is None or (plan is not None and
                    same_json_value(started, invocation)), "tool start/plan mismatch")
            if started is not None:
                attempted_tools += 1
            if result is not None:
                require(started is not None and isinstance(result, dict) and
                        set(result) == {"tool_call_id", "content"} and
                        result["tool_call_id"] == invocation["call_id"],
                        "tool result/start mismatch")
                results[invocation["call_id"]] = tool_result_content(
                    result["content"], legacy=completion.message.get("function_call") is not None)
                completed_tools += 1
            else:
                pending.append(invocation)
                if started is not None:
                    unknown.add(invocation["call_id"])
        require(completed_tools + len(pending) <= tool_limit,
                "recorded tool batch exceeds execution budget")
        if pending:
            require(saved_history is None, "incomplete tool batch was committed")
            # pending_tool_calls historically includes both unknown and
            # never-started calls. Keep that view, but make the distinction
            # explicit for reconciliation, scoped to this round and choice.
            batch = dict(round_index=turn, choice_index=choice_index, calls=[])
            for index, invocation in enumerate(invocations):
                key = invocation["call_id"]
                status = ("RESULT_RECORDED" if key in results else
                          "OUTCOME_UNKNOWN" if key in unknown else "NOT_STARTED")
                batch["calls"].append(dict(index=index, call_id=key, state=status))
            if not unknown and requests >= limit:
                return finish("REQUEST_BUDGET_EXHAUSTED", "No request budget "
                    "remains to submit tool results; do not start more tools.",
                    pending=pending, results=results, batch=batch)
            return finish("TOOL_OUTCOME_UNKNOWN" if unknown else "TOOLS_PENDING",
                "Reconcile started calls without results; never automatically "
                "replay them." if unknown else "Revalidate the complete batch "
                "against the current allowlist and remaining budgets before "
                "explicitly executing only calls that never started.",
                pending=pending, results=results, batch=batch)
        history = append_tool_results(history, completion, results)
        require(saved_history is None or same_json_value(saved_history, history),
                "tool history mismatch")
        # A missing history receipt is recoverable from complete durable results.
    return finish("REQUEST_BUDGET_EXHAUSTED", "Do not automatically extend the "
                  "request budget; all known tool results are retained.")


def inspect_recovery(directory):
    directory = Path(directory).resolve(strict=True)
    try:
        with journal_lock(directory):
            return _inspect(directory)
    except BlockingIOError:
        return dict(state="ACTIVE_RUN", automatic_retry=False,
                    next_action="Wait for the writer to stop; do not replay.")
    except (OSError, ValueError, KeyError, TypeError, RuntimeError) as error:
        return dict(state="RECORDS_INVALID", automatic_retry=False,
                    next_action="Preserve evidence and reconcile manually.",
                    error=str(error))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--directory", required=True, type=Path)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    try:
        result = inspect_recovery(args.directory)
    except (OSError, ValueError, RuntimeError):
        parser.exit(1, "Cannot open --directory. Check the run path and permissions.\n")
    if args.output:
        try:
            output = args.output.resolve()
            if (not output.is_relative_to(ROOT / ".q4t-work") or
                    output.is_relative_to(args.directory.resolve())):
                parser.exit(1, "Choose --output in .q4t-work outside the run directory.\n")
            save_receipt(output, result)
        except (OSError, ValueError, RuntimeError):
            # Failure can also occur during fsync after a complete file was linked.
            parser.exit(1, "Cannot confirm --output. Check the destination before retrying.\n")
    # Only fixed guidance and counts are public. Even exception text may
    # contain a private file name or a field read from the journal.
    public = {key: result[key] for key in (
        "state", "next_action", "automatic_retry", "requests", "completed_tool_calls",
        "attempted_tool_calls", "rejected_tool_calls", "remaining_requests", "remaining_tool_calls",
        "choice_count", "cancellation_note") if key in result}
    if "error" in result:
        public["error"] = "Invalid records. Use --output for private diagnostics."
    print(json.dumps(public, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()

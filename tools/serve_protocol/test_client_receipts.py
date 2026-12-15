"""Real SDK bridge and read-only journal contracts; CPU fixtures, no model."""
from copy import deepcopy
from dataclasses import asdict
from email.message import Message
from http.server import BaseHTTPRequestHandler, HTTPServer
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from tools.ci.selected_unit import pinned_node_sdk

CLIENT_ROOT = Path(os.environ.get("Q4T_CLIENT_ARTIFACT_ROOT", ROOT)).resolve()
sys.path.insert(0, str(ROOT / "tools/examples"))  # Public fixture helpers.
sys.path.insert(0, str(CLIENT_ROOT / "tools/examples"))
sys.path.insert(0, str(CLIENT_ROOT / "tools/serve_protocol"))
import chat_client
import js_client
from js_client import JsSdkClient, JsSdkError
from test_chat_client import capabilities
import tool_recovery

for module, relative in ((chat_client, "tools/examples/chat_client.py"),
                         (js_client, "tools/serve_protocol/js_client.py"),
                         (tool_recovery, "tools/examples/tool_recovery.py")):
    if Path(module.__file__).resolve() != CLIENT_ROOT/relative:
        raise RuntimeError("test imported a different client artifact")

MODEL = "qwen3.8-flash-next"
READ_TOOLS = [dict(type="function", function=dict(name="read_project_record"))]


def response(request, *, finish="stop", review_error=False):
    """Synthetic public protocol fixture, not model/business quality evidence."""
    categories = json.loads((ROOT / "docs/serve-transport-v1.schema.json").read_bytes())[
        "$defs"]["moderationCategoryMap"]["required"]
    flags = {key: key == "violence" and finish == "content_filter" for key in categories}
    report = dict(type="moderation_results", model=MODEL, results=[dict(
        type="moderation_result", model=MODEL, flagged=finish == "content_filter",
        categories=flags, category_scores={key: .9 if flags[key] else .1 for key in categories},
        category_applied_input_types={key: ["text"] for key in categories})])
    error = dict(type="error", code="classifier_unavailable", message="Fixture")
    logprobs = dict(content=[dict(token="A", bytes=[65], logprob=-.5,
                                 top_logprobs=[])], refusal=None)
    message = dict(role="assistant", content="A")
    if finish == "content_filter":
        message["content"] = None
        logprobs = None
    elif finish == "tool_calls":
        logprobs["content"] = []
        message = dict(role="assistant", content=None, tool_calls=[dict(
            id="read-1", type="function", function=dict(name="read_project_record",
            arguments='{"path":"docs/MODEL.md","start_line":1,"line_count":8}'))])
    count = request.get("n", 1)
    return dict(id=request["request_id"], model=request["model"], created=1, service_tier="default",
        object="chat.completion", choices=[dict(index=i, message=deepcopy(message),
            finish_reason=finish, logprobs=deepcopy(logprobs)) for i in range(count)],
        usage=dict(prompt_tokens=20, completion_tokens=count, total_tokens=20+count),
        metadata=dict(stage="saved"),
        moderation=dict(input=error if review_error else deepcopy(report),
                        output=deepcopy(report)),
        q4t_moderation_usage=dict(input_tokens=41, output_tokens=23, model_steps=2))


def wire(value, stream):
    if not stream:
        return json.dumps(value).encode()
    envelope = {k: value[k] for k in ("id", "model", "created", "service_tier")}
    envelope["object"] = "chat.completion.chunk"
    events = []
    for choice in value["choices"]:
        message = deepcopy(choice["message"])
        for index, call in enumerate(message.get("tool_calls", [])):
            call["index"] = index
        events.append(dict(envelope, usage=None, choices=[dict(
            index=choice["index"], delta=message, finish_reason=None,
            logprobs=choice.get("logprobs"))]))
        events.append(dict(envelope, usage=None, choices=[dict(
            index=choice["index"], delta={}, finish_reason=choice["finish_reason"],
            logprobs=None)]))
    if "moderation" in value:
        events.append(dict(envelope, choices=[], moderation=value["moderation"],
            q4t_moderation_usage=value["q4t_moderation_usage"]))
    if value.get("usage") is not None:
        events.append(dict(envelope, choices=[], usage=value["usage"]))
    return ("".join("data: "+json.dumps(v)+"\r\n\r\n" for v in events)+
            "data: [DONE]\r\n\r\n").encode()


class ReviewBoundaries(unittest.TestCase):
    def test_input_block_skips_generation_while_output_block_keeps_budget(self):
        for stream in (False, True):
            for direction in ("input", "output"):
                request = dict(request_id="filter", model=MODEL, thinking_token_budget=0,
                    moderation=dict(model=MODEL, policy={direction: dict(mode="block")}))
                value = response(request, finish="content_filter")
                if direction == "input":
                    value["usage"] = dict(prompt_tokens=0, completion_tokens=0, total_tokens=0)
                else:
                    value["usage"].update(completion_tokens_details=dict(reasoning_tokens=0),
                        q4t_thinking_budget=dict(limit=0, consumed=0, forced_closure_tokens=0))
                parse = chat_client.read_sse if stream else chat_client.read_json
                with self.subTest(stream=stream, direction=direction):
                    parsed = parse(io.BytesIO(wire(value, stream)))
                    chat_client.validate_output_receipts(request, parsed)
                    if direction == "input":
                        value["usage"].update(completion_tokens=1, total_tokens=1)
                    else:
                        del value["usage"]["q4t_thinking_budget"]
                    with self.assertRaises(chat_client.ProtocolError):
                        chat_client.validate_output_receipts(request, parse(io.BytesIO(wire(value, stream))))

    def test_capture_callback_cannot_unblock_tool_calls(self):
        for stream in (False, True):
            with self.subTest(stream=stream):
                policy = dict(input=dict(mode="block"))
                request = chat_client.make_request([dict(role="user", content="A")], READ_TOOLS,
                    stream=stream, moderation=dict(model=MODEL, policy=policy))
                value = response(request, finish="tool_calls")
                value["moderation"]["input"] = response(
                    request, finish="content_filter")["moderation"]["input"]
                body = io.BytesIO(wire(value, stream))
                body.status = 200
                body.headers = Message()
                body.headers["Content-Type"] = "text/event-stream" if stream else "application/json"
                def capture(_):
                    request["moderation"]["policy"]["input"]["mode"] = "score"
                api = chat_client.ChatClient("http://127.0.0.1/v1")
                with patch.object(api, "_post", return_value=body) as post:
                    with self.assertRaisesRegex(chat_client.ProtocolError, "survived moderation block"):
                        api.complete(request, sink=capture)
                    post.assert_called_once()
                self.assertEqual(request["moderation"]["policy"]["input"]["mode"], "score")

    def test_filtered_turn_cannot_include_calls(self):
        request = dict(model=MODEL, request_id="test")
        value = response(request, finish="tool_calls")
        value["choices"][0]["finish_reason"] = "content_filter"
        for reader, stream in ((chat_client.read_json, False), (chat_client.read_sse, True)):
            with self.subTest(stream=stream), self.assertRaisesRegex(
                    chat_client.ProtocolError, "tool call finish mismatch"):
                reader(io.BytesIO(wire(value, stream)))


class SdkReceipts(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.sdk = cls.enterClassContext(pinned_node_sdk(ROOT / ".q4t-work/serve-protocol-20261103/sdk"))

    def call(self, *, stream, choices=1, review_error=False, malformed=False,
             include_usage=True, reuse_request=False):
        observed, errors = [], []

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_):
                pass

            def do_POST(self):
                try:
                    if self.path != "/v1/chat/completions":
                        raise ValueError("unexpected endpoint")
                    size = int(self.headers["Content-Length"])
                    if not 0 < size <= 131072:
                        raise ValueError("unexpected request size")
                    request = json.loads(self.rfile.read(size))
                    value = response(request, review_error=review_error)
                    if stream and not include_usage:
                        del value["usage"]
                    if malformed == "missing":
                        del value["moderation"], value["q4t_moderation_usage"]
                    elif malformed:
                        value["q4t_moderation_usage"]["input_tokens"] = -1
                    raw = wire(value, request["stream"])
                    observed.append((request, value, raw))
                    self.send_response(200)
                    self.send_header("Content-Type", "text/event-stream" if
                        request["stream"] else "application/json")
                    self.send_header("Content-Length", str(len(raw)))
                    self.send_header("Connection", "close")
                    self.end_headers()
                    # Exercise the actual Node HTTP adapter and inherited pipe.
                    for offset in range(0, len(raw), 37):
                        self.wfile.write(raw[offset:offset+37])
                    self.wfile.flush()
                except Exception as error:
                    errors.append(repr(error))

        server = HTTPServer(("127.0.0.1", 0), Handler)
        thread = threading.Thread(target=server.serve_forever,
                                  kwargs=dict(poll_interval=.02), daemon=True)
        thread.start()
        request = chat_client.make_request([dict(role="user", content="A")], [],
            stream=stream, moderation=dict(model=MODEL))
        request["n"] = choices
        request["logprobs"] = True
        request["service_tier"] = "priority"
        if stream:
            request["stream_options"]["include_usage"] = include_usage
        client = JsSdkClient(f"http://127.0.0.1:{server.server_port}", self.sdk, timeout=3)
        sink = io.BytesIO()
        original = deepcopy(request)

        def capture(chunk):
            if reuse_request:
                request["stream_options"]["include_usage"] = True
            return sink.write(chunk)

        try:
            if malformed:
                with self.assertRaises(JsSdkError):
                    client.complete(request, sink=sink.write)
            else:
                result = client.complete(request, sink=capture)
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=2)
        self.assertFalse(thread.is_alive())
        self.assertEqual(errors, [])
        self.assertEqual(len(observed), 1)  # No retry, including invalid wire.
        sent, value, raw = observed[0]
        self.assertEqual(sent, original)
        if reuse_request:
            self.assertNotEqual(request, original)
        self.assertEqual(sink.getvalue(), raw)
        if malformed:
            return
        expected = (chat_client.read_sse(io.BytesIO(raw), require_usage=include_usage) if stream
                    else chat_client.read_json(io.BytesIO(raw)))
        self.assertEqual(asdict(result), asdict(expected))
        selected = result.select(choices-1) if choices > 1 else result
        self.assertEqual((selected.created, selected.service_tier), (1, "default"))
        self.assertEqual(selected.metadata, None if stream else {"stage": "saved"})
        self.assertEqual(selected.usage is None, stream and not include_usage)
        self.assertEqual(selected.moderation, value["moderation"])
        self.assertEqual(selected.q4t_moderation_usage, value["q4t_moderation_usage"])
        self.assertEqual(selected.logprobs, value["choices"][0]["logprobs"])

    def test_missing_requested_review_has_no_retry(self):
        for stream in (False, True):
            with self.subTest(stream=stream):
                self.call(stream=stream, malformed="missing")

    def test_single_json(self):
        self.call(stream=False)

    def test_single_sse(self):
        self.call(stream=True)

    def test_multiple_json(self):
        self.call(stream=False, choices=2)

    def test_multiple_sse(self):
        self.call(stream=True, choices=2)

    def test_multiple_sse_without_requested_usage(self):
        self.call(stream=True, choices=2, include_usage=False)

    def test_multiple_sse_keeps_original_usage_request_when_sink_reuses_it(self):
        self.call(stream=True, choices=2, include_usage=False, reuse_request=True)

    def test_score_error_is_preserved(self):
        self.call(stream=True, review_error=True)

    def test_invalid_metadata_fails_without_retry(self):
        self.call(stream=True, malformed=True)


class RecoveryReceipts(unittest.TestCase):
    def journal(self, *, stream=False, finish="stop", legacy=False):
        root = Path(os.environ.get("Q4T_TEST_OUTPUT_DIR",
                                   ROOT/"build/client-receipt-contracts"))
        root.mkdir(parents=True, exist_ok=True)
        folder = tempfile.TemporaryDirectory(dir=root)
        self.addCleanup(folder.cleanup)
        directory = Path(folder.name)
        with tool_recovery.journal_lock(directory, create=True):
            pass
        history = [dict(role="user", content="A")]
        tools = READ_TOOLS if finish == "tool_calls" else []
        request = chat_client.make_request(history, tools, stream=stream)
        if not legacy:
            request["logprobs"] = True
        values = {
            "run-started.json": dict(journal_version=1 if legacy else chat_client.COMPLETION_RECEIPT_VERSION,
                initial_messages=history,
                max_requests=4, max_tool_calls=8, model=MODEL),
            "capabilities.json": capabilities(),
            "round-00-request.json": request,
            "round-00-submitted.json": dict(request_id=request["request_id"])}
        value = response(request, finish=finish)
        if legacy:
            del value["moderation"], value["q4t_moderation_usage"]
            del value["choices"][0]["logprobs"]
        raw = wire(value, stream)
        completion = (chat_client.read_sse if stream else chat_client.read_json)(
            io.BytesIO(raw))
        values["round-00-response.json"] = asdict(completion)
        if legacy:
            for key in ("logprobs", "moderation", "q4t_moderation_usage", "created", "service_tier", "metadata"):
                del values["round-00-response.json"][key]
        for name, value in values.items():
            tool_recovery.save_receipt(directory/name, value)
        (directory/"round-00-wire.bin").write_bytes(raw)
        return directory, history, completion

    def inspect(self, directory):
        before = {p.name: p.read_bytes() for p in directory.iterdir()}
        result = tool_recovery.inspect_recovery(directory)
        self.assertFalse(result["automatic_retry"])
        self.assertEqual(before, {p.name: p.read_bytes() for p in directory.iterdir()})
        return result

    def test_consistent_wire_and_receipt_cannot_authorize_undeclared_tools(self):
        for stream in (False, True):
            for legacy in (False, True):
                with self.subTest(stream=stream, legacy=legacy):
                    directory, _, _ = self.journal(stream=stream, legacy=legacy, finish="tool_calls")
                    path = directory/"round-00-request.json"
                    request = json.loads(path.read_bytes())
                    path.write_text(json.dumps(dict(request, tools=[])))
                    result = self.inspect(directory)
                    self.assertEqual(result["state"], "RECORDS_INVALID")
                    self.assertEqual(result["error"], "tool outside request selection")
                    self.assertNotIn("pending_tool_calls", result)

    def test_recovery_rechecks_probability_request_before_tools(self):
        for stream in (False, True):
            with self.subTest(stream=stream):
                directory, _, _ = self.journal(stream=stream, finish="tool_calls")
                self.assertEqual(self.inspect(directory)["state"], "TOOLS_PENDING")
                path = directory / "round-00-request.json"
                request = json.loads(path.read_bytes())
                path.write_text(json.dumps(dict(request, logprobs=False)))
                result = self.inspect(directory)
                self.assertEqual(result["state"], "RECORDS_INVALID")
                self.assertEqual(result["error"], "unexpected Chat logprobs")
                self.assertNotIn("pending_tool_calls", result)

    def test_recovery_requires_review_even_when_wire_and_receipt_agree(self):
        for stream in (False, True):
            with self.subTest(stream=stream):
                directory, _, _ = self.journal(stream=stream, legacy=True, finish="tool_calls")
                path = directory/"round-00-request.json"
                request = json.loads(path.read_bytes())
                self.assertEqual(self.inspect(directory)["state"], "TOOLS_PENDING")
                path.write_text(json.dumps(dict(request, moderation=dict(model=MODEL))))
                self.assertEqual(self.inspect(directory)["state"], "RECORDS_INVALID")

    def test_metadata_roundtrip_json_and_sse(self):
        for stream in (False, True):
            with self.subTest(stream=stream):
                directory, _, _ = self.journal(stream=stream)
                self.assertEqual(self.inspect(directory)["state"], "FINAL_RESPONSE_SAVED")

    def test_modified_report_usage_or_logprobs_is_invalid(self):
        for field in ("moderation", "q4t_moderation_usage", "logprobs"):
            with self.subTest(field=field):
                directory, _, _ = self.journal()
                path = directory/"round-00-response.json"
                value = json.loads(path.read_text())
                if field == "moderation":
                    value[field]["input"]["results"][0]["category_scores"]["violence"] = .2
                elif field == "logprobs":
                    value[field]["content"][0]["logprob"] = -.6
                else:
                    value[field]["input_tokens"] += 1
                path.write_text(json.dumps(value))
                result = self.inspect(directory)
                self.assertEqual(result["state"], "RECORDS_INVALID")
                self.assertIn("wire/receipt mismatch", result["error"])

    def test_content_filter_is_terminal_without_tools_or_history(self):
        for stream in (False, True):
            with self.subTest(stream=stream):
                directory, history, _ = self.journal(stream=stream, finish="content_filter")
                result = self.inspect(directory)
                self.assertEqual(result["state"], "CONTENT_FILTERED")
                self.assertEqual(result["messages"], history)
                self.assertEqual(result["attempted_tool_calls"], 0)
                self.assertEqual(result["pending_tool_calls"], [])
                self.assertEqual(result["requests"], 1)

    def test_content_filter_cannot_commit_history_or_tool_execution(self):
        for name in ("round-00-history.json", "round-00-tool-000-started.json"):
            with self.subTest(receipt=name):
                directory, history, _ = self.journal(finish="content_filter")
                tool_recovery.save_receipt(directory/name, history)
                self.assertEqual(self.inspect(directory)["state"], "RECORDS_INVALID")

    def test_older_receipts_without_optional_fields_remain_readable(self):
        directory, _, _ = self.journal(legacy=True)
        self.assertEqual(self.inspect(directory)["state"], "FINAL_RESPONSE_SAVED")

    def test_business_metadata_is_bound_to_wire_in_current_receipts(self):
        directory, _, _ = self.journal()
        path = directory / "round-00-response.json"
        saved = json.loads(path.read_bytes())
        self.assertEqual(saved["metadata"], {"stage": "saved"})
        for labels in (None, {}, {"stage": "other"}):
            path.write_text(json.dumps(dict(saved, metadata=labels)))
            self.assertEqual(self.inspect(directory)["state"], "RECORDS_INVALID")
        del saved["metadata"]
        path.write_text(json.dumps(saved))
        self.assertEqual(self.inspect(directory)["state"], "RECORDS_INVALID")
        start = directory / "run-started.json"
        start.write_text(json.dumps(dict(json.loads(start.read_bytes()), journal_version=2)))
        self.assertEqual(self.inspect(directory)["state"], "FINAL_RESPONSE_SAVED")
        del saved["service_tier"]
        path.write_text(json.dumps(saved))
        self.assertEqual(self.inspect(directory)["state"], "RECORDS_INVALID")

    def test_envelope_receipt_rejects_modified_or_partially_removed_fields(self):
        directory, _, _ = self.journal()
        path = directory / "round-00-response.json"
        original = json.loads(path.read_bytes())
        for key, value in (("created", 2), ("created", True), ("service_tier", "priority"),
                           ("service_tier", None)):
            path.write_text(json.dumps(dict(original, **{key: value})))
            self.assertEqual(self.inspect(directory)["state"], "RECORDS_INVALID")
        for key in ("created", "service_tier"):
            path.write_text(json.dumps({k: v for k, v in original.items() if k != key}))
            self.assertEqual(self.inspect(directory)["state"], "RECORDS_INVALID")
        path.write_text(json.dumps({k: v for k, v in original.items()
                                    if k not in ("created", "service_tier")}))
        self.assertEqual(self.inspect(directory)["state"], "RECORDS_INVALID")

    def test_reviewed_tools_preserve_pending_and_unknown_boundaries(self):
        directory, history, completion = self.journal(finish="tool_calls")
        self.assertEqual(self.inspect(directory)["state"], "TOOLS_PENDING")
        plan = [asdict(p) for p in chat_client.prepare_tool_calls(completion,
            {"read_project_record": lambda _: None})]
        tool_recovery.save_receipt(directory/"round-00-plan.json", plan)
        tool_recovery.save_receipt(directory/"round-00-tool-000-started.json", plan[0])
        result = self.inspect(directory)
        self.assertEqual(result["state"], "TOOL_OUTCOME_UNKNOWN")
        self.assertEqual(result["attempted_tool_calls"], 1)
        self.assertEqual(result["messages"], history)


if __name__ == "__main__":
    unittest.main()

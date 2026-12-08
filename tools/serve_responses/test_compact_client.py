"""Exercise stored compact resources using the installed SDK's strict types."""
from importlib.util import find_spec
import unittest


@unittest.skipUnless(find_spec("openai"), "requires the OpenAI Python SDK")
class CompactReader(unittest.TestCase):
    @staticmethod
    def window(output):
        return dict(id="cmp_1", object="response.compaction", created_at=1, output=output,
                    usage=dict(input_tokens=2, output_tokens=1, total_tokens=3,
                               input_tokens_details={"cached_tokens": 0, "cache_write_tokens": 0},
                               output_tokens_details={"reasoning_tokens": 0}))

    def test_saved_error_representations_preserve_their_wire_type(self):
        from pydantic import ValidationError
        from tools.serve_responses.compact_client import CompactWindow

        item = dict(type="mcp_call", id="mcp_1", arguments="{}", name="read",
                    server_label="project")
        for error in ('{"code":"historical"}',
                      dict(type="http_error", code=503, message="offline"),
                      dict(type="mcp_protocol_error", code=-1, message="closed"),
                      dict(type="mcp_tool_execution_error", content={"code": "denied"})):
            raw = self.window([dict(item, error=error)])
            with self.subTest(error=error):
                self.assertEqual(CompactWindow.model_validate(raw, strict=True).to_dict(), raw)
        for error in ({"type": "unknown"}, {"type": "http_error", "code": True},
                      {"type": "mcp_tool_execution_error"}):
            with self.subTest(error=error), self.assertRaises(ValidationError):
                CompactWindow.model_validate(self.window([dict(item, error=error)]),
                                             strict=True)

    def test_sealed_windows_require_the_memory_and_approval_fields(self):
        from pydantic import ValidationError
        from tools.serve_responses.compact_client import CompactWindow

        raw = self.window([dict(id="c_1", type="compaction", encrypted_content="sealed"),
                           dict(id="a_1", type="mcp_approval_response", approve=False,
                                approval_request_id="req_1")])
        self.assertEqual(CompactWindow.model_validate(raw, strict=True).to_dict(), raw)
        for index, field in [(0, "encrypted_content"), (1, "approve"), (1, "approval_request_id")]:
            invalid = [item.copy() for item in raw["output"]]
            del invalid[index][field]
            with self.subTest(field=field), self.assertRaises(ValidationError):
                CompactWindow.model_validate(dict(raw, output=invalid), strict=True)

    def test_compaction_stream_uses_typed_progress_and_items(self):
        import json
        from importlib import import_module
        from pathlib import Path
        from typing import get_args

        from openai import DefaultHttpxClient, OpenAI, Stream
        from tools.serve_responses.compact_client import CompactStreamEvent

        httpx = import_module(DefaultHttpxClient.__base__.__module__)
        root = Path(__file__).resolve().parents[2]
        wire = (root / "docs/evidence/serve-compaction-business-20261109/automatic.wire").read_bytes()
        original = [json.loads(row[5:]) for row in wire.splitlines() if row.startswith(b"data:")]
        requests = []

        def reply(request):
            requests.append((request.method, request.url.path, json.loads(request.content)["stream"]))
            return httpx.Response(200, headers={"Content-Type": "text/event-stream"}, content=wire)

        with OpenAI(api_key="replay", base_url="http://thor.test/v1",
                    http_client=httpx.Client(transport=httpx.MockTransport(reply))) as client:
            raw = client.responses.with_raw_response.create(model="thor", input="compact", stream=True)
            with raw.parse(to=Stream[CompactStreamEvent]) as stream:
                events = list(stream)
        self.assertEqual(requests, [("POST", "/v1/responses", True)])
        self.assertEqual([(e.type, e.sequence_number) for e in events],
                         [(e["type"], e["sequence_number"]) for e in original])
        progress, = [e for e in events if e.type == "response.compaction.compacting"]
        self.assertEqual(get_args(type(progress).model_fields["type"].annotation), (progress.type,))
        added, done = [e.item for e in events if e.type in ("response.output_item.added",
                       "response.output_item.done") and e.output_index == progress.output_index]
        stored = events[-1].response.output[progress.output_index]
        for item in (added, done, stored):
            self.assertEqual(get_args(type(item).model_fields["type"].annotation), ("compaction",))
            self.assertEqual(item.id, progress.item_id)
        self.assertEqual(added.encrypted_content, "")
        expected = original[-1]["response"]["output"][progress.output_index]["encrypted_content"]
        self.assertTrue(expected)
        self.assertEqual((done.encrypted_content, stored.encrypted_content), (expected, expected))

    def test_progress_requires_item_and_sequence(self):
        from pydantic import TypeAdapter, ValidationError
        from tools.serve_responses.compact_client import CompactStreamEvent

        adapter = TypeAdapter(CompactStreamEvent)
        fields = dict(type="response.compaction.compacting", item_id="cmp_example",
                      output_index=0, sequence_number=3)
        for missing in ("item_id", "output_index", "sequence_number"):
            with self.subTest(missing=missing), self.assertRaises(ValidationError):
                adapter.validate_python({k: v for k, v in fields.items() if k != missing})

    def test_compatible_reader_covers_the_public_event_catalog(self):
        import json
        from pathlib import Path
        from typing import get_args
        from openai.types.responses import ResponseStreamEvent
        from tools.serve_responses.compact_client import CompatibleStreamEvent

        root = Path(__file__).resolve().parents[2]
        catalog = json.loads((root / "docs/serve-responses-execution-audit-v1.json").read_bytes())
        expected = {e["tag"] for e in catalog["groups"]["response_event"]}
        def tags(union):
            members = get_args(get_args(union)[0])
            return [tag for model in members for tag in get_args(model.model_fields["type"].annotation)]

        declared = tags(CompatibleStreamEvent)
        self.assertEqual(set(declared), expected)
        self.assertEqual(len(declared), len(expected))
        def text_delta(union):
            return next(model for model in get_args(get_args(union)[0])
                        if "response.output_text.delta" in get_args(model.model_fields["type"].annotation))
        self.assertIs(text_delta(CompatibleStreamEvent), text_delta(ResponseStreamEvent))

    def test_shell_data_contract_preserves_output_and_rejects_malformed_outcomes(self):
        from pydantic import TypeAdapter, ValidationError
        from tools.serve_responses.compact_client import CompatibleStreamEvent

        adapter = TypeAdapter(CompatibleStreamEvent)
        indices = dict(command_index=0, output_index=1, sequence_number=7)
        for suffix, fields in (
                ("command.added", {"command": ""}),
                ("command.delta", {"delta": "日", "obfuscation": None}),
                ("command.done", {"command": "日"}),
                ("output_content.delta", {"item_id": "call_7", "delta": {"stderr": "警告", "stdout": ""}}),
                ("output_content.done", {"item_id": "call_7", "output": [
                    {"stdout": "", "stderr": "警告", "outcome": {"type": "exit", "exit_code": 0}},
                    {"stdout": "partial", "stderr": "", "outcome": {"type": "timeout"}}]})):
            event = dict(indices, type="response.shell_call_" + suffix, **fields)
            with self.subTest(kind=suffix):
                parsed = adapter.validate_python(event, strict=True)
                self.assertEqual(parsed.model_dump(by_alias=True, exclude_unset=True), event)
                with self.assertRaises(ValidationError):
                    adapter.validate_python({k: v for k, v in event.items() if k != "command_index"}, strict=True)
        for invalid in ({"type": "exit"}, {"type": "exit", "exit_code": False}, {"type": "unknown"}):
            event = dict(indices, type="response.shell_call_output_content.done", item_id="call_7",
                         output=[{"outcome": invalid, "stdout": "", "stderr": ""}])
            with self.subTest(outcome=invalid), self.assertRaises(ValidationError):
                adapter.validate_python(event, strict=True)

    def test_strict_replay_of_both_retained_tool_streams(self):
        import copy
        import gzip
        import json
        from pathlib import Path
        from pydantic import TypeAdapter, ValidationError
        from tools.serve_audit.response_event_matrix import changed_field
        from tools.serve_responses.compact_client import CompatibleStreamEvent

        folder = Path(__file__).resolve().parents[2] / "docs/evidence/serve-response-tool-event-readers-20261209"
        adapter = TypeAdapter(CompatibleStreamEvent)
        for case in ("local_command", "mcp_failure"):
            events = json.loads(gzip.decompress((folder / (case + ".json.gz")).read_bytes()))
            for event in events:
                with self.subTest(case=case, sequence=event["sequence_number"]):
                    received = adapter.validate_python(event, strict=True)
                    fields = received.model_dump(mode="json", by_alias=True, exclude_unset=True)
                    self.assertIsNone(changed_field(event, fields))
            invalid = copy.deepcopy(events[0])
            invalid["response"]["prompt_cache_retention"] = "other"
            with self.assertRaises(ValidationError):
                adapter.validate_python(invalid, strict=True)
            if case == "mcp_failure":
                invalid = copy.deepcopy(events[-1])
                failed, = [item for item in invalid["response"]["output"] if item["type"] == "mcp_call"]
                failed["error"] = {"type": "unknown", "message": "test"}
                with self.assertRaises(ValidationError):
                    adapter.validate_python(invalid, strict=True)

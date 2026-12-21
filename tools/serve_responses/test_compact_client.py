"""Exercise stored compact resources using the installed SDK's strict types."""
from importlib.util import find_spec
import unittest
from unittest.mock import Mock


@unittest.skipUnless(find_spec("openai"), "requires the OpenAI Python SDK")
class CompactReader(unittest.TestCase):
    def test_compact_selectors_fail_before_sdk_copy(self):
        from tools.serve_responses.compact_client import compact_window
        client = Mock()
        for option in ('multi_agent', 'beta'):
            for bad in (0, 1, None, 'false', []):
                with self.subTest(option=option, value=bad), self.assertRaises(ValueError):
                    compact_window(client, {'model': 'm'}, **{option: bad})
        client.with_options.assert_not_called()

    @staticmethod
    def window(output):
        return dict(id="cmp_1", object="response.compaction", created_at=1, output=output,
                    usage=dict(input_tokens=2, output_tokens=1, total_tokens=3,
                               input_tokens_details={"cached_tokens": 0, "cache_write_tokens": 0},
                               output_tokens_details={"reasoning_tokens": 0}))

    def test_public_window_checks_the_original_http_reply(self):
        import json
        from types import SimpleNamespace
        from tools.serve_responses.compact_client import _compact_reply

        seal = dict(id="cmp_one", type="compaction", encrypted_content="q4tc1:cmp_one:q4t1:fixture")
        msg = dict(type="message", id="q", role="user", status="completed",
                   content=[dict(type="input_text", text="Question")])
        data = dict(self.window([msg, seal]), id="resp_a")

        def read(value=data, status=200, **headers):
            body = value if isinstance(value, bytes) else json.dumps(value).encode()
            wire = SimpleNamespace(status_code=status, content=body,
                                   headers={"content-type": "application/json", **headers})
            return _compact_reply(SimpleNamespace(http_response=wire)).to_dict()

        self.assertEqual(read(), data)
        self.assertEqual(read(**{"content-type": "Application/JSON; charset=utf-8"}), data)
        for args in ({"status": 206}, {"content-range": "bytes 0-1/2"}, {"content-length": "1"},
                     {"content-type": "text/plain"}, {"content-encoding": "unknown"},
                     {"transfer-encoding": "chunked", "content-length": "1"}):
            with self.subTest(args=args), self.assertRaises(ValueError):
                read(**args)
        text = json.dumps(data).encode()
        for bad in (text[:-1], b'\xff', text.replace(b'"id":', b'"id":"other","id":', 1),
                    text.replace(b'"total_tokens": 3', b'"total_tokens": 3.00000000000000001'),
                    text.replace(b'"cached_tokens": 0', b'"cached_tokens": false')):
            with self.subTest(value=bad), self.assertRaises(ValueError):
                read(bad)
        for fields in (dict(created_at=-1), dict(id="resp_"), dict(usage=None),
                       dict(output=[]), dict(output=[msg]), dict(output=[msg, seal, msg]),
                       dict(output=[dict(msg, phase="commentary"), seal]),
                       dict(output=[msg, dict(seal, encrypted_content="q4tc1:cmp_one:q4t1:")]),
                       dict(output=[msg, dict(seal, id="cmp_two")]), dict(image={}),
                       dict(usage=dict(data["usage"], input_tokens_details={"cached_tokens": 3})),
                       dict(usage=dict(data["usage"], output_tokens_details={"reasoning_tokens": 2}))):
            with self.subTest(fields=fields), self.assertRaises(ValueError):
                read(dict(data, **fields))

    def test_selected_compact_agent_history(self):
        import json
        from types import SimpleNamespace
        from tools.serve_responses.compact_client import _compact_reply

        call = dict(id="c", type="multi_agent_call", action="wait_agent", call_id="w",
                    arguments='{"target":"root/reader"}', agent={"agent_name": "root"})
        result = dict(id="r", type="multi_agent_call_output", action="wait_agent",
                      call_id="w", output=[dict(type="output_text", text="37")])
        child = dict(id="m", type="message", role="assistant", status="completed",
                     agent={"agent_name": "root/reader"},
                     content=[dict(type="output_text", text="37", annotations=[])])
        seal = dict(id="s", type="compaction", encrypted_content="q4tc1:s:q4t1:fixture")

        def read(items, selected=True):
            data = dict(self.window([*items, seal]), id="resp_a")
            wire = SimpleNamespace(status_code=200, content=json.dumps(data).encode(),
                                   headers={"content-type": "application/json"})
            value = _compact_reply(SimpleNamespace(http_response=wire), selected)
            self.assertEqual(value.to_dict(), data)
            return value.output

        items = [call, child, result]
        value = read(items)
        self.assertEqual(value[1].agent.agent_name, "root/reader")
        self.assertEqual(value[2].output[0].text, "37")
        with self.assertRaises(ValueError):
            read(items, False)
        for invalid in ([call], [result], [result, call], [call, dict(result, action="list_agents")],
                        [call, result, dict(result, id="dup")], [dict(call, arguments="[]"), result],
                        [dict(child, role="user")], [call, dict(result, status="completed")]):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                read(invalid)

    def test_public_compact_local_aliases_and_retained_archive(self):
        from tools.serve_responses.compact_client import CompactWindow, _compact_prefix

        marker = dict(id="cmp_a", type="compaction", encrypted_content="q4tc1:cmp_a:q4t1:value")
        local = dict(type="local_shell_call", id="cmd", call_id="op", status="completed",
                     action=dict(type="exec", command=["read"], env={}))
        result = dict(type="local_shell_call_output", id="out", call_id="op", output="ok")
        pending = dict(type="tool_search_call", id="query", call_id="op",
                       status="incomplete", execution="client", arguments={})
        stored = dict(type="custom_tool_call", id="c", name="read", call_id="op",
                      status="completed", input="version")
        archived = self.window([stored])
        self.assertEqual(CompactWindow.model_validate(archived, strict=True).to_dict(), archived)
        _compact_prefix([pending, local, result, marker])
        legacy = dict(type="local_shell_call_output", id="op", output="ok")
        _compact_prefix([local, legacy, marker])
        self.assertNotIn("call_id", legacy)
        for items in ([stored], [result], [local, result, dict(result, id="other")],
                      [local, dict(legacy, call_id=None)], [local, dict(legacy, id="unknown")],
                      [local, dict(local, id="next", call_id="cmd")],
                      [local, dict(local, id="next", call_id="second"), dict(result, id="second")],
                      [local, dict(result, status="incomplete")],
                      [dict(pending, status="completed"), local, result]):
            with self.subTest(items=items), self.assertRaises(ValueError):
                _compact_prefix([*items, marker])

    def test_public_window_keeps_decimal_meaning_and_distinguishes_booleans(self):
        from tools.serve_responses.compact_client import _same_values

        self.assertTrue(_same_values({"value": [-1]}, {"value": [-1.0]}))
        self.assertFalse(_same_values(1, True))
        self.assertFalse(_same_values(True, 1))
        for value in (-9223372036854775808, -1000000000000000128):
            self.assertEqual(value, float(value))
            self.assertFalse(_same_values({"n": [value]}, {"n": [float(value)]}))

    def test_public_history_distinguishes_web_results_and_stored_fields(self):
        import json
        from types import SimpleNamespace
        from tools.serve_responses.compact_client import _compact_reply

        def read(items):
            data = dict(self.window(items), id="resp_window")
            wire = SimpleNamespace(content=json.dumps(data).encode(), status_code=200,
                                   headers={"content-type": "application/json"})
            return _compact_reply(SimpleNamespace(http_response=wire))

        seal = dict(id="cmp_one", type="compaction", encrypted_content="q4tc1:cmp_one:q4t1:opaque")
        web = dict(type="web_search_call", id="web", status="completed")
        image = dict(type="image_result", image_url="https://example.com/image",
                     source_website_url="https://example.com/", image_width=65)
        for item in (web, dict(web, action={"type": "search", "query": "q"}, results=[]),
                     dict(web, results=None), dict(web, results=[image])):
            self.assertEqual(read([item, seal]).to_dict()["output"][0], item)
        self.assertEqual(read([dict(web, results=[image]), seal]).output[0].results[0].image_width, 65)
        from tools.serve_responses.compact_client import CompactWindow
        find = dict(type="find_in_page", url="https://example.org/a", pattern="text")
        legacy = dict(web, action=dict(find, type="find"))
        archive = self.window([legacy])
        self.assertEqual(CompactWindow.model_validate(archive, strict=True).to_dict(), archive)
        for action in (find, dict(type="open_page"), dict(type="open_page", url=None),
                       dict(type="search", queries=["x"])):
            item = dict(web, status="incomplete", action=action)
            self.assertEqual(read([item, seal]).to_dict()["output"][0], item)
        for items in ([dict(seal, created_by="test")], [dict(web, action=None), seal],
                      [legacy, seal], [dict(web, action=dict(type="search", query=None)), seal],
                      [dict(web, results=[dict(image, image_width="65")]), seal],
                      [dict(type="reasoning", id="r", summary=[], encrypted_content="other"), seal]):
            with self.subTest(items=items), self.assertRaises(ValueError):
                read(items)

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

    def test_compact_history_keeps_parallel_calls_and_media_results(self):
        from pydantic import ValidationError
        from tools.serve_responses.compact_client import CompactWindow

        common = dict(status="completed", caller={"type": "program", "caller_id": "owner"})
        owner = dict(type="program", id="pc", call_id="owner", code="return 1", fingerprint="opaque")
        done = dict(type="program_output", id="po", call_id="owner", result="1", status="completed")
        fn = dict(id="fc", type="function_call", name="read", arguments="{}", call_id="one", **common)
        raw = dict(id="cc", type="custom_tool_call", name="raw", input="doc", call_id="two", **common)
        file = dict(type="input_file", filename="log.txt", file_id="file_1")
        image = dict(type="input_image", image_url="https://example.com/chart.png", detail="auto")
        doc = dict(id="co", type="custom_tool_call_output", output=[file], call_id="two", **common)
        plot = dict(id="fo", type="function_call_output", output=[image], call_id="one", **common)
        for items in ([fn], [fn, raw, doc, plot], [fn, raw, plot, doc]):
            window = self.window([owner, *items])
            typed = CompactWindow.model_validate(window, strict=True)
            self.assertEqual(typed.to_dict(), window)
            for item in typed.output[1:]:
                self.assertEqual(item.caller.caller_id, "owner")
        for invalid in ([fn, doc], [raw, plot], [fn, fn], [fn, plot, plot], [plot, fn],
                        [fn, dict(plot, call_id="lost")], [dict(fn, caller={"type": "program"})],
                        [fn, dict(plot, caller={"type": "program"})], [dict(fn, call_id="")],
                        [fn, dict(plot, caller={"type": "direct"})], [done, fn], [done, done],
                        [dict(done, call_id="lost")], [fn, dict(plot, id="fc")]):
            with self.subTest(invalid=invalid), self.assertRaises(ValidationError):
                CompactWindow.model_validate(self.window([owner, *invalid]), strict=True)
        for index, item in enumerate([fn, raw, doc, plot]):
            for field in ("status", "id", "call_id"):
                invalid = [fn, raw, doc, plot]
                invalid[index] = {k: v for k, v in item.items() if k != field}
                with self.subTest(item=item["type"], field=field), self.assertRaises(ValidationError):
                    CompactWindow.model_validate(self.window([owner, *invalid]), strict=True)

    def test_custom_input_projection_requires_a_consistent_native_window(self):
        from pydantic import ValidationError
        from tools.serve_responses.compact_client import CompactWindow

        call = dict(type="custom_tool_call", id="cc", call_id="c", name="read", input="rev")
        result = dict(type="custom_tool_call_output", id="co", call_id="c", output=[
            dict(type="input_file", filename="rev.txt", file_data="data:text/plain;base64,Nzk0")])
        seal = dict(type="compaction", id="cmp_x", encrypted_content="q4tc1:cmp_x:q4t1:example")
        for items in ([call, seal], [call, result, seal],
                      [dict(call, status="completed"), dict(result, status="completed"), seal]):
            raw = self.window(items)
            self.assertEqual(CompactWindow.model_validate(raw, strict=True).to_dict(), raw)
        for bad in ([call], [call, result], [call, dict(seal, id="other")],
                    [call, dict(result, status="completed"), seal],
                    [dict(call, status="completed"), result, seal],
                    [dict(call, status=None), seal], [call, dict(result, status="unknown"), seal],
                    [call, dict(result, call_id="other"), seal],
                    [call, result, dict(result, id="twice"), seal]):
            with self.subTest(bad=bad), self.assertRaises(ValidationError):
                CompactWindow.model_validate(self.window(bad), strict=True)

    def test_compact_program_and_discovery_are_typed(self):
        from pydantic import ValidationError
        from tools.serve_responses.compact_client import CompactWindow

        definition = dict(type="function", name="read", parameters={}, strict=False,
                          output_schema={"type": "string"}, allowed_callers=["programmatic"])
        search = dict(call_id="find", execution="client", status="completed")
        items = [
            dict(type="additional_tools", id="add", role="developer", tools=[definition]),
            dict(type="tool_search_call", id="s1", arguments={"query": "log"}, **search),
            dict(type="tool_search_output", id="s2", tools=[definition], **search),
            dict(type="program", id="pc", call_id="p", code="return 1", fingerprint="opaque"),
            dict(type="program_output", id="po", call_id="p", result="1", status="completed"),
        ]
        window = self.window(items)
        typed = CompactWindow.model_validate(window, strict=True)
        self.assertEqual(typed.to_dict(), window)
        self.assertEqual(typed.output[0].tools[0].output_schema, {"type": "string"})
        for index, override in [(0, {"tools": [dict(definition, output_schema="bad")]}),
                                (1, {"execution": "other"}), (2, {"tools": [dict(definition, name=2)]}),
                                (3, {"fingerprint": None}), (4, {"result": 1})]:
            invalid = items.copy()
            invalid[index] = dict(items[index], **override)
            with self.subTest(index=index), self.assertRaises(ValidationError):
                CompactWindow.model_validate(self.window(invalid), strict=True)

    def test_compact_search_progress_does_not_consume_the_result(self):
        from pydantic import ValidationError
        from tools.serve_responses.compact_client import CompactWindow

        for execution, key in (("server", None), ("client", "lookup")):
            header = dict(execution=execution, call_id=key, status="completed")
            call = dict(type="tool_search_call", id="s", arguments={}, **header)
            done = dict(type="tool_search_output", id="r", tools=[], **header)
            progress = dict(done, id="step", status="in_progress")
            window = self.window([call, progress, done])
            self.assertEqual(CompactWindow.model_validate(window, strict=True).to_dict(), window)
            for items in ([call, progress], [done], [call, dict(done, call_id="different")],
                          [call, done, dict(done, id="again")]):
                with self.subTest(items=items), self.assertRaises(ValidationError):
                    CompactWindow.model_validate(self.window(items), strict=True)

    def test_retained_attachments_keep_roles_and_original_detail(self):
        from pydantic import ValidationError
        from tools.serve_responses.compact_client import CompactWindow

        assistant = dict(type="message", id="msg1", role="assistant", phase="commentary",
                         status="completed", content=[dict(type="input_text", text="seen"),
                         dict(type="input_file", filename="note.txt", file_data="QUJD")])
        image = dict(type="input_image", file_id="file_chart", detail="original")
        call = dict(type="function_call", id="fc", status="completed", call_id="c",
                    name="read", namespace="project", arguments="{}")
        result = dict(type="function_call_output", id="out", status="completed", call_id="c",
                      output=[image], namespace="project")
        window = self.window([assistant, call, result])
        self.assertEqual(CompactWindow.model_validate(window, strict=True).to_dict(), window)
        mixed = [*assistant["content"], dict(type="output_text", text="seen", annotations=[])]
        for invalid in ([dict(assistant, content=mixed)], [call, dict(result, namespace="other")],
                        [call, dict(result, output=[dict(image, detail="invalid")])]):
            with self.assertRaises(ValidationError):
                CompactWindow.model_validate(self.window(invalid), strict=True)

    def test_compact_program_requires_live_parent_for_patch_and_shell(self):
        from pydantic import ValidationError
        from tools.serve_responses.compact_client import CompactWindow

        parent = dict(type="program", id="pc", call_id="p", code="return 1", fingerprint="opaque")
        done = dict(type="program_output", id="po", call_id="p", result="1", status="completed")
        owner = dict(caller={"type": "program", "caller_id": "p"}, call_id="c", status="completed")
        for kind, fields, result in (
            ("apply_patch_call", dict(operation={"type": "delete_file", "path": "fixture"}), "ok"),
            ("shell_call", dict(action={"commands": ["fixture"]}),
             [dict(stdout="ok", stderr="", outcome={"type": "exit", "exit_code": 0})]),
        ):
            child = dict(type=kind, id="child", **fields, **owner)
            output = dict(type=kind+"_output", id="out", output=result, **owner)
            window = self.window([parent, child, output, done])
            self.assertEqual(CompactWindow.model_validate(window, strict=True).to_dict(), window)
            for invalid in ([child], [parent, done, child], [parent, child, dict(output, call_id="other")],
                            [parent, dict(child, status="in_progress")]):
                with self.subTest(kind=kind), self.assertRaises(ValidationError):
                    CompactWindow.model_validate(self.window(invalid), strict=True)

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

    def test_program_and_hosted_shell_items_remain_typed_in_the_combined_stream(self):
        from pydantic import TypeAdapter, ValidationError
        from tools.serve_responses.compact_client import CompatibleStreamEvent

        adapter = TypeAdapter(CompatibleStreamEvent)
        parent = dict(type="program", id="prog_1", call_id="call_1", code="text(1)", fingerprint="fp")
        child = dict(type="shell_call", id="sh_2", call_id="call_2", status="completed",
                     action=dict(commands=["pwd"], timeout_ms=None, max_output_length=None),
                     environment=dict(type="container_reference", container_id="cntr_x"),
                     caller=dict(type="program", caller_id="call_1"))
        output = dict(type="shell_call_output", id="sho_2", call_id="call_2", status="completed",
                      output=[], max_output_length=None, caller=child["caller"])
        for item in (parent, child, output, dict(type="program_output", id="po", call_id="call_1",
                                                result="1", status="completed")):
            frame = dict(type="response.output_item.done", sequence_number=3, output_index=1, item=item)
            parsed = adapter.validate_python(frame, strict=True)
            self.assertEqual(parsed.model_dump(exclude_unset=True, by_alias=True), frame)
            if "caller" in item:
                self.assertEqual(parsed.item.caller.caller_id, "call_1")
                with self.assertRaises(ValidationError):
                    adapter.validate_python(dict(frame, item=dict(item, caller={"type": "program"})),
                                            strict=True)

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

    def test_saved_namespace_tools_and_function_argument_names(self):
        import copy
        import json
        from pathlib import Path
        from pydantic import TypeAdapter, ValidationError
        from openai.types.responses import ResponseFunctionCallArgumentsDoneEvent
        from tools.serve_audit.response_event_matrix import DIRECTORY, changed_field, load_corpus
        from tools.serve_responses.compact_client import CompatibleStreamEvent

        root = Path(__file__).resolve().parents[2]
        spec = json.loads((root / "docs/evidence" / DIRECTORY / "sources.json").read_bytes())
        spec["captures"] = [c for c in spec["captures"] if c["name"] in {"custom_tool", "function_reasoning"}]
        _, cases = load_corpus(root, spec)
        adapter = TypeAdapter(CompatibleStreamEvent)
        namespace = cases["custom_tool"][2][0]
        parsed = adapter.validate_python(namespace, strict=True)
        self.assertEqual(parsed.response.tools[0].name, "project")
        self.assertEqual(parsed.response.tools[0].tools[0].name, "raw")
        self.assertIsNone(changed_field(namespace, parsed.model_dump(mode="json", by_alias=True, exclude_unset=True)))
        for field, value in (("type", "invalid"), ("name", 7)):
            invalid = copy.deepcopy(namespace)
            invalid["response"]["tools"][0]["tools"][0][field] = value
            with self.subTest(field=field), self.assertRaises(ValidationError):
                adapter.validate_python(invalid, strict=True)

        done, = [e for e in cases["function_reasoning"][2] if e["type"] == "response.function_call_arguments.done"]
        owner = cases["function_reasoning"][2][-1]["response"]["output"][done["output_index"]]
        self.assertEqual(owner["id"], done["item_id"])
        self.assertNotIn("name", done)
        for event in (done, {**done, "name": owner["name"]}):
            parsed = adapter.validate_python(event, strict=True)
            self.assertIsInstance(parsed, ResponseFunctionCallArgumentsDoneEvent)
            self.assertEqual(type(parsed).__name__, ResponseFunctionCallArgumentsDoneEvent.__name__)
            self.assertEqual(getattr(parsed, "name", None), event.get("name"))
            self.assertEqual(parsed.model_dump(mode="json", by_alias=True, exclude_unset=True), event)
        if "name" in ResponseFunctionCallArgumentsDoneEvent.model_fields:
            for name in (None, 3):
                with self.subTest(name=name), self.assertRaises(ValidationError):
                    adapter.validate_python({**done, "name": name}, strict=True)
        else:
            self.assertIs(type(parsed), ResponseFunctionCallArgumentsDoneEvent)

    def test_public_failure_keeps_its_wire_error_code(self):
        import copy
        import json
        from pathlib import Path
        from pydantic import TypeAdapter, ValidationError
        from tools.serve_audit.response_event_matrix import changed_field, frames
        from tools.serve_responses.compact_client import CompatibleStreamEvent

        root = Path(__file__).resolve().parents[2]
        record = root / "docs/evidence/serve-responses-errors-20261126/cpu-captures.json"
        event = frames(json.loads(record.read_bytes())["sse"].encode())[-1]
        self.assertEqual(event["type"], "response.failed")
        adapter = TypeAdapter(CompatibleStreamEvent)
        parsed = adapter.validate_python(event, strict=True)
        self.assertEqual(parsed.response.error.code, "server_error")
        self.assertIsNone(changed_field(event, parsed.model_dump(mode="json", by_alias=True, exclude_unset=True)))
        internal = copy.deepcopy(event)
        internal["response"]["error"]["code"] = "background_execution_interrupted"
        with self.assertRaises(ValidationError):
            adapter.validate_python(internal, strict=True)

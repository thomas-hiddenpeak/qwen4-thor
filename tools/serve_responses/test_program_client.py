"""Check that strict program events preserve the caller and reject malformed items."""
from importlib.util import find_spec
import unittest


@unittest.skipUnless(find_spec("openai"), "requires the OpenAI Python SDK")
class ProgramEvents(unittest.TestCase):
    @staticmethod
    def tools(*definitions):
        from pydantic import TypeAdapter
        from tools.serve_responses.program_client import ProgramResponse

        return TypeAdapter(ProgramResponse.model_fields["tools"].annotation).validate_python(
            list(definitions), strict=True)

    @staticmethod
    def event(item):
        from pydantic import TypeAdapter
        from tools.serve_responses.program_client import ProgramStreamEvent

        data = {"type": "response.output_item.done", "output_index": 0,
                "sequence_number": 7, "item": item}
        return TypeAdapter(ProgramStreamEvent).validate_python(data, strict=True)

    def test_program_and_result_round_trip(self):
        from pydantic import ValidationError

        for item, required in [
            (dict(type="program", id="pr_1", call_id="call_1", code="return 1",
                  fingerprint="opaque"), "fingerprint"),
            (dict(type="program_output", id="po_1", call_id="call_1", result="1",
                  status="completed"), "result"),
        ]:
            with self.subTest(kind=item["type"]):
                self.assertEqual(self.event(item).item.to_dict(), item)
                with self.assertRaises(ValidationError):
                    self.event({k: v for k, v in item.items() if k != required})

    def test_child_call_requires_its_program_id(self):
        from pydantic import ValidationError

        item = dict(type="function_call", name="read_revision", call_id="call_2",
                    id="fc_1", arguments="{}", caller=dict(type="program", caller_id="call_1"))
        self.assertEqual(self.event(item).item.caller.caller_id, "call_1")
        with self.assertRaises(ValidationError):
            self.event(dict(item, caller={"type": "program"}))

    def test_supported_declarations_preserve_and_validate_caller_modes(self):
        from pydantic import ValidationError

        for definition in (dict(type="function", name="find"),
                           dict(type="custom", name="raw"), dict(type="apply_patch"),
                           dict(type="shell"), dict(type="code_interpreter", container="cntr_1"),
                           dict(type="mcp", server_label="records")):
            with self.subTest(tool=definition["type"]):
                for modes in (["programmatic"], ["direct", "programmatic"], None):
                    fields = dict(definition, allowed_callers=modes)
                    self.assertEqual(self.tools(fields)[0].to_dict(), fields)
                self.assertNotIn("allowed_callers", self.tools(definition)[0].to_dict())
                for invalid in ("programmatic", ["unknown"]):
                    with self.assertRaises(ValidationError):
                        self.tools(dict(definition, allowed_callers=invalid))

    def test_namespace_children_keep_their_own_contracts(self):
        from pydantic import ValidationError

        definition = dict(type="namespace", name="project", description="Project documents")
        function = dict(type="function", name="read", allowed_callers=["programmatic"],
                        output_schema={"type": "object"})
        custom = dict(type="custom", name="raw", allowed_callers=["direct"])
        namespace, = self.tools(dict(definition, tools=[function, custom]))
        self.assertEqual([tool.to_dict() for tool in namespace.tools], [function, custom])
        for invalid in (dict(function, allowed_callers=[1]), dict(custom, allowed_callers="direct"),
                        dict(function, output_schema="object"), {"type": "apply_patch"}):
            with self.subTest(child=invalid), self.assertRaises(ValidationError):
                self.tools(dict(definition, tools=[invalid]))

    def test_patch_items_expose_a_typed_program_caller(self):
        from pydantic import ValidationError

        for item in (dict(type="apply_patch_call", operation={"type": "delete_file", "path": "file"}),
                     dict(type="apply_patch_call_output", output="absent")):
            item.update(id="item_1", call_id="call_2", status="completed")
            observed = self.event(dict(item, caller={"type": "program", "caller_id": "call_parent"}))
            self.assertEqual(observed.item.caller.caller_id, "call_parent")
            self.assertEqual(self.event(dict(item, caller={"type": "direct"})).item.caller.type, "direct")
            with self.assertRaises(ValidationError):
                self.event(dict(item, caller={"type": "program"}))

    def test_async_and_deferred_flags_preserve_wire_presence(self):
        from pydantic import ValidationError

        def declaration(data):
            return self.tools(data)[0]

        def call(data):
            return self.event(data).item

        for parse, base, flags in (
            (declaration, dict(type="function", name="read"), ("async", "defer_loading")),
            (declaration, dict(type="custom", name="raw"), ("async", "defer_loading")),
            (declaration, dict(type="mcp", server_label="records"), ("defer_loading",)),
            (call, dict(type="function_call", name="read", call_id="c", arguments="{}"), ("async",)),
            (call, dict(type="custom_tool_call", name="raw", call_id="c", input="hi"), ("async",)),
        ):
            for field in flags:
                with self.subTest(kind=base["type"], field=field):
                    self.assertNotIn(field, parse(base).to_dict())
                    for value in (True, False, None):
                        data = {**base, field: value}
                        typed = parse(data)
                        self.assertIs(getattr(typed, "async_" if field == "async" else field), value)
                        self.assertEqual(typed.to_dict(), data)
                    for invalid in ("later", 1):
                        with self.assertRaises(ValidationError):
                            parse({**base, field: invalid})

    def test_discovered_declarations_use_the_same_types_as_the_original_tools(self):
        from pydantic import ValidationError

        header = dict(type="tool_search_output", id="ts_1", call_id=None,
                      status="completed", execution="server")
        for kind in ("function", "custom"):
            child = {"type": kind, "name": "read", "async": False, "defer_loading": True,
                     "allowed_callers": ["programmatic"]}
            if kind == "function":
                child["output_schema"] = {"type": "object"}
            namespace = dict(type="namespace", name="project", description="Docs", tools=[child])
            found = self.event(dict(header, tools=[namespace])).item.tools[0].tools[0]
            declared = self.tools(namespace)[0].tools[0]
            for obj in (found, declared):
                self.assertIs(obj.async_, False)
                self.assertIs(obj.defer_loading, True)
                self.assertEqual(obj.to_dict(), child)
            for invalid in ({"async": "later"}, {"defer_loading": []}, {"allowed_callers": ["bad"]}):
                bad = dict(namespace, tools=[{**child, **invalid}])
                with self.subTest(kind=kind, invalid=invalid), self.assertRaises(ValidationError):
                    self.event(dict(header, tools=[bad]))

    def test_search_discriminator_required_fields_and_execution(self):
        from pydantic import ValidationError

        header = dict(id="ts_2", execution="client", status="in_progress", call_id="search")
        for kind, payload in (("tool_search_call", {"arguments": {"query": "doc"}}),
                              ("tool_search_output", {"tools": []})):
            data = dict(header, type=kind, **payload)
            self.assertEqual(self.event(data).item.to_dict(), data)
            for key in ("id", "execution", "status", *payload):
                with self.subTest(kind=kind, missing=key), self.assertRaises(ValidationError):
                    self.event({k: v for k, v in data.items() if k != key})
            for invalid in (dict(execution="remote"), dict(status="running"), dict(call_id=12)):
                with self.assertRaises(ValidationError):
                    self.event({**data, **invalid})
        definition = dict(type="tool_search", execution="client", parameters={"type": "object"})
        self.assertEqual(self.tools(definition)[0].to_dict(), definition)
        with self.assertRaises(ValidationError):
            self.tools(dict(definition, execution="remote"))

    def test_history_preserves_response_and_conversation_custom_item_shapes(self):
        from pydantic import TypeAdapter, ValidationError
        from tools.serve_responses.program_client import ProgramConversationItem, ProgramResponseItem

        stored = TypeAdapter(ProgramResponseItem)
        conversation = TypeAdapter(ProgramConversationItem)
        for row in ({"type": "custom_tool_call", "call_id": "c", "input": "doc", "name": "raw", "async": True},
                    {"type": "custom_tool_call_output", "call_id": "c", "output": "title"}):
            self.assertEqual(conversation.validate_python(row, strict=True).to_dict(), row)
            complete = dict(row, id="item_1", status="completed")
            self.assertEqual(stored.validate_python(complete, strict=True).to_dict(), complete)
            for required in ("id", "status"):
                with self.subTest(kind=row["type"], missing=required), self.assertRaises(ValidationError):
                    stored.validate_python({k: v for k, v in complete.items() if k != required}, strict=True)

    def test_history_rejects_invalid_flags_and_discovered_children(self):
        from pydantic import TypeAdapter, ValidationError
        from tools.serve_responses.program_client import ProgramConversationItem, ProgramResponseItem

        call = {"id": "fc", "type": "function_call", "call_id": "c", "status": "completed",
                "name": "read", "arguments": "{}", "async": False}
        child = {"type": "custom", "name": "raw", "async": True, "defer_loading": False}
        found = dict(type="tool_search_output", id="ts", call_id=None, execution="server", status="completed",
                     tools=[dict(type="namespace", name="project", description="Docs", tools=[child])])
        for model in (ProgramResponseItem, ProgramConversationItem):
            reader = TypeAdapter(model)
            self.assertIs(reader.validate_python(call, strict=True).async_, False)
            discovered = reader.validate_python(found, strict=True).tools[0].tools[0]
            self.assertIs(discovered.async_, True)
            self.assertIs(discovered.defer_loading, False)
            for bad in ({**call, "async": 1}, dict(found, tools=[{**child, "defer_loading": "later"}]),
                        dict(found, tools=[dict(type="custom")])):
                with self.assertRaises(ValidationError):
                    reader.validate_python(bad, strict=True)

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

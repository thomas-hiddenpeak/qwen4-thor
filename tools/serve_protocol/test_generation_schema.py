"""Generation graph acceptance, independent from the native worker."""
from decimal import Decimal
import unittest

from jsonschema import Draft202012Validator
from tools.serve_protocol import build_contract, cases
from tools.serve_protocol.check_contract import Validator, load_validators
from tools.serve_protocol.generation_schema import generation_schema


def closed(**properties):
    return dict(type="object", properties=properties, required=list(properties),
                additionalProperties=False)


def wrapping(depth, child):
    for _ in range(depth):
        child = closed(value=child)
    return child


def output(node, strict=True):
    return dict(cases.base(), response_format=dict(type="json_schema",
                json_schema=dict(name="answer", strict=strict, schema=node)))


TEXT = dict(type="string")
MISSING = dict(closed(x=TEXT), required=[])


class GenerationSchema(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.chat = Validator(build_contract.chat_schema())
        cls.routes = load_validators()

    def test_closed_shape_and_companion_have_separate_jobs(self):
        draft = Draft202012Validator(build_contract.chat_schema())
        for node in (dict(type="string"), dict(type="object"), closed(v=True)):
            self.assertFalse(draft.is_valid(dict(cases.base(), tools=[
                cases.tool(strict=True, parameters=node)])))
        for strict in (None, False):
            self.chat.validate(output(MISSING, strict))
            self.chat.validate(dict(cases.base(), tools=[cases.tool(strict=strict, parameters=MISSING)]))
        self.assertFalse(self.chat.is_valid(output(MISSING)))
        self.assertFalse(self.chat.is_valid(output(dict(MISSING, required=["other"]), False)))

    def test_disabled_and_filtered_functions(self):
        invalid = cases.tool("bad", strict=True, parameters=MISSING)
        good = cases.tool("good", strict=True)
        request = dict(cases.base(), tools=[good, invalid])
        allowed = dict(type="allowed_tools", allowed_tools=dict(mode="auto", tools=[]))
        for choice in ("none", allowed):
            self.chat.validate(dict(request, tool_choice=choice))
        allowed["allowed_tools"]["tools"].append(dict(type="function", function=dict(name="good")))
        for choice in ("auto", allowed):
            errors = list(self.chat.iter_errors(dict(request, tool_choice=choice)))
            self.assertIn(["tools", 1, "function", "parameters", "required"],
                          [list(e.absolute_path) for e in errors])
        legacy = dict(cases.base(), functions=[invalid["function"]])
        self.chat.validate(dict(legacy, function_call="none"))
        for extra in ({}, dict(function_call=None), dict(parallel_tool_calls=True)):
            self.assertFalse(self.chat.is_valid(dict(legacy, **extra)))
        self.chat.validate(dict(cases.base(), tools=[good, cases.tool("open", parameters=dict(type="object"))]))

    def test_nested_required_and_replay(self):
        for child in (dict(type="array", items=MISSING), dict(anyOf=[TEXT, MISSING])):
            body = output(closed(value=child))
            self.assertFalse(self.routes["preflight"].is_valid(dict(request=body)))
            self.assertFalse(self.routes["chat"].is_valid(body))
            self.assertFalse(self.routes["chat"].is_valid(dict(body, store=True, q4t_replay_only=True)))
        # A tool's local definitions are separate from the answer's.
        schema = {"$defs": {"x": closed(a=TEXT)}, "$ref": "#/$defs/x"}
        request = dict(output(schema), tools=[cases.tool(strict=True, parameters={"$ref": "#/$defs/x"})])
        self.assertFalse(self.chat.is_valid(request))

    def test_refs_use_actual_nodes_and_canonical_indices(self):
        for ref in ("#%2F$defs/甲~1~0", "#/$defs/%E7%94%B2~1~0"):
            self.chat.validate(output({"$defs": {"甲/~": closed()}, "$ref": ref, "anyOf": [closed()]}))
        for ref in ("#/default", "#/properties", "#/$defs", "#/properties/v/anyOf/00",
                    "#/%ZZ", "#/%ff", "#/a~2", "file:///local", "#/properties/v/anyOf/-"):
            node = closed(v=dict(anyOf=[TEXT, {"$ref": ref}]))
            self.assertFalse(self.chat.is_valid(output(dict(node, default=TEXT))))
        self.chat.validate(output(closed(v=dict(anyOf=[TEXT, {"$ref": "#/properties/v/anyOf/0"}]))))
        self.chat.validate(output(closed(**{"01": TEXT, "other": {"$ref": "#/properties/01"}})))

    def test_root_cycle_and_productive_recursion(self):
        self.assertFalse(self.chat.is_valid(output({"$ref": "#"})))
        self.assertFalse(self.chat.is_valid(output({"$ref": "#/$defs/x", "$defs": {"x": {"$ref": "#"}}})))
        self.chat.validate(output(closed(child=dict(anyOf=[dict(type="null"), {"$ref": "#"}]))))
        self.assertFalse(self.chat.is_valid(output({"$defs": {"x": TEXT}, "$ref": "#/$defs/x"})))
        self.assertFalse(self.chat.is_valid(output(dict(closed(), **{"$defs": {"unused": MISSING}}))))

    def test_depth_includes_items_and_properties_not_ref_or_union(self):
        for n, valid in ((9, True), (10, False)):
            leaf = dict(anyOf=[{"$ref": "#/properties/first"}, dict(type="null")])
            node = closed(first=TEXT, second=wrapping(n, leaf))
            self.assertEqual(self.chat.is_valid(output(node)), valid)
        for n, valid in ((8, True), (9, False)):
            root = closed(first=closed(x=TEXT), again=wrapping(n, {"$ref": "#/properties/first"}))
            self.assertEqual(self.chat.is_valid(output(root)), valid)

    def test_exact_values_and_length_relations(self):
        for node in (dict(type="integer", enum=[False]), dict(type="object", const=[], additionalProperties=False),
                     dict(type="integer", const=Decimal("1.0000000000000000000001")),
                     dict(type="string", minLength=2, maxLength=1),
                     dict(type="array", minItems=3, maxItems=2, items=TEXT)):
            self.assertFalse(self.chat.is_valid(output(closed(x=node))))
        self.chat.validate(output(closed(x=dict(type=["integer", "null"], enum=[None, Decimal("1.0")]))))

    def test_aggregate_budgets(self):
        def valid(schema):
            spec = dict(schema=schema, strict=True)
            return not list(generation_schema(self.chat, "schema", spec, {}))
        def enumeration(start, size):
            return dict(type="integer", enum=list(range(start, start+size)))
        def fields(size):
            return closed(**{str(i): TEXT for i in range(size)})
        for extra, expected in ((0, True), (1, False)):
            self.assertEqual(valid(closed(a=fields(2499), b=fields(2499+extra))), expected)
            self.assertEqual(valid(closed(a=enumeration(0, 500), b=enumeration(500, 500+extra))), expected)
            self.assertEqual(valid(closed(x=dict(type="string", const="甲"*(119999+extra)))), expected)
            values = [str(i) for i in range(250)]
            last = "文" * (15000 - sum(map(len, values)) + extra)
            self.assertEqual(valid(closed(x=dict(type="string", enum=[*values, last]))), expected)

    def test_malformed_shape_fails_validation_without_raising_type_errors(self):
        for data in (dict(required=[{}]), dict(type=[{}]), {"$ref": []}, {"$defs": None},
                     dict(required=None), dict(properties=[]), dict(anyOf="x"), dict(items=False)):
            self.assertFalse(self.chat.is_valid(output(dict(closed(), **data))))


if __name__ == "__main__":
    unittest.main()

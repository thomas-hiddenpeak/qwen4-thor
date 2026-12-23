"""Generation graph acceptance, independent from the native worker."""
from decimal import Decimal
import json
import unittest

from jsonschema import Draft202012Validator, ValidationError
from tools.serve_protocol import build_contract, cases
from tools.serve_protocol.check_contract import Validator, load_validators, strict_json
from tools.serve_protocol.generation_schema import generation_schema
from tools.serve_protocol.response_tools import validate_stored_request, validate_stored_results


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

    def test_compiled_advisory_schema_on_all_chat_inputs(self):
        ref = {"$ref": "#/$defs/missing"}
        body = dict(cases.base(), tools=[cases.tool(parameters=ref)])
        self.chat.validate(body)
        for options in (dict(tool_choice="required"), dict(parallel_tool_calls=False),
                        dict(response_format=dict(type="json_object"))):
            request = dict(body, **options)
            paths = [list(e.absolute_path) for e in self.chat.iter_errors(request)]
            self.assertIn(["tools", 0, "function", "parameters", "$ref"], paths)
            self.assertFalse(self.routes["preflight"].is_valid(dict(request=request)))
            self.assertFalse(self.routes["chat"].is_valid(request))
            self.assertFalse(self.routes["chat"].is_valid(
                dict(request, store=True, q4t_replay_only=True)))
            self.chat.validate(dict(request, tool_choice="none"))

    def test_open_arguments_use_their_own_graph_before_selection(self):
        allowed = dict(type="allowed_tools", allowed_tools=dict(mode="auto", tools=[]))
        open_args = {"$defs": {"x": True}, "additionalProperties": {"$ref": "#/$defs/x"}}
        other = cases.tool("other", strict=True)
        other["function"]["parameters"]["$defs"] = {"foreign": TEXT}
        body = dict(cases.base(), tools=[other, cases.tool(parameters=open_args)])
        self.chat.validate(body)
        allowed["allowed_tools"]["tools"].append(dict(type="function", function=dict(name="other")))
        self.chat.validate(dict(body, tool_choice=allowed))
        for invalid in ({"$ref": "#/$defs/foreign"}, {"properties": {"v": {"type": "bad"}}}):
            body["tools"][1]["function"]["parameters"] = invalid
            self.assertFalse(self.chat.is_valid(body))
            self.assertFalse(self.chat.is_valid(dict(body, tool_choice=allowed)))
            empty = dict(allowed, allowed_tools=dict(mode="auto", tools=[]))
            self.chat.validate(dict(body, tool_choice=empty))

    def test_legacy_parallel_auto_skips_only_unconstrained_definitions(self):
        fn = dict(name="read", strict=None, parameters=dict(additionalProperties=dict(
            minLength=2, maxLength=1)))
        body = dict(cases.base(), functions=[fn], function_call="auto")
        self.assertFalse(self.chat.is_valid(body))
        self.chat.validate(dict(body, function_call="none"))
        parallel = dict(body, parallel_tool_calls=True)
        self.chat.validate(parallel)
        self.chat.validate(dict(parallel, function_call=None, tool_choice=None))
        for options in (dict(function_call=dict(name="read")),
                        dict(response_format=dict(type="json_object")),
                        dict(functions=[fn, dict(name="other", strict=True)])):
            self.assertFalse(self.chat.is_valid(dict(parallel, **options)))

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

    def responses(self, valid, **kwargs):
        for endpoint in ("responses", "input_tokens"):
            with self.subTest(endpoint=endpoint, request=kwargs):
                request = {"input": "read", **kwargs}
                self.assertEqual(self.routes[endpoint].is_valid(request), valid)

    def test_inline_result_selectors_and_reused_ids(self):
        call = dict(type="function_call", call_id="one", name="read", arguments="{}")
        other = dict(call, call_id="two", namespace="project")
        result = dict(type="function_call_output", output="ok")
        explicit = dict(result, call_id="one")
        scoped = dict(result, call_id=None, name="read", namespace="project")
        before = json.dumps([call, other, scoped, result])
        self.responses(True, input=[call, other, scoped, result])
        self.assertEqual(json.dumps([call, other, scoped, result]), before)
        self.responses(True, input=[call, other, explicit, result])
        for items in ([result], [call], [call, other, result, scoped],
                      [call, explicit, call, explicit], [call, explicit, result],
                      [call, dict(explicit, namespace="project")],
                      [call, dict(explicit, name="write")],
                      [dict(call, status="incomplete"), result],
                      [dict(call, id="item"), dict(result, id="item")]):
            self.responses(False, input=items)
        for field in ("name", "namespace", "call_id"):
            item = dict(call, **{field: "中文" * 43})
            self.responses(False, input=[item, dict(result, call_id=item["call_id"])])
        for field in ("name", "namespace"):
            body = dict(input=[call, dict(explicit, **{field: "wrong"})])
            error = next(self.routes["responses"].iter_errors(body))
            self.assertEqual(error.validator, "anyOf")  # Public and beta branches.
            self.assertEqual([list(e.absolute_path) for e in error.context], [["input", 1, field]] * 2)

    def test_result_uses_schema_visible_at_invocation(self):
        fn = dict(type="function", name="read", output_schema=dict(type="integer"))
        newer = dict(fn, output_schema=TEXT)
        scope = dict(type="namespace", name="docs", description="Project", tools=[fn])
        call = dict(type="function_call", call_id="a", name="read", arguments="{}", namespace="docs")
        first = dict(call, **{"async": True})
        add = dict(type="additional_tools", role="developer", tools=[dict(scope, tools=[newer])])
        last = dict(call, call_id="b")
        result = dict(type="function_call_output", call_id="b", output='"ok"')
        inferred = dict(type=result["type"], namespace="docs", output="792")
        items = [first, add, last, result, inferred]
        self.responses(True, tools=[scope, newer], input=items)
        for i, value in [(3, "792"), (4, '"ok"')]:
            invalid = items.copy()
            invalid[i] = dict(items[i], output=value)
            body = dict(tools=[scope, newer], input=invalid)
            self.responses(False, **body)
            error = next(self.routes["responses"].iter_errors(body))
            self.assertEqual([list(e.absolute_path) for e in error.context], [["input", i, "output"]] * 2)
        custom = dict(scope, tools=[dict(type="custom", name="read")])
        self.responses(True, tools=[scope], input=[dict(add, tools=[custom]), call,
                                                   dict(inferred, output="opaque")])

    def test_output_json_limits_and_exact_numbers(self):
        fn = dict(type="function", name="read", output_schema={})
        call = dict(type="function_call", name="read", call_id="a", arguments="{}")
        def check(ok, text, node):
            self.responses(ok, tools=[dict(fn, output_schema=node)],
                           input=[call, dict(type="function_call_output", call_id="a", output=text)])
        for value in ('{"v":1,"v":2}', r'"\ud800"', 'NaN', '[] true',
                      '[' * 65 + '0' + ']' * 65, '[' + '0,' * 65535 + '0]'):
            check(False, value, {})
        check(True, '[' * 64 + '0' + ']' * 64, {})
        check(True, '0.10000000000000001', dict(enum=[Decimal('0.10000000000000001')]))
        check(False, '0.1', dict(enum=[Decimal('0.10000000000000001')]))
        check(False, 'true', dict(const=Decimal(1)))
        check(True, 'null', {"$defs": {"x": True}, "$ref": "#/$defs/x"})
        check(False, 'null', {"$defs": {"x": False}, "$ref": "#/$defs/x"})
        check(True, [dict(type="input_text", text="raw")], dict(type="integer"))
        check(True, "untyped", None)

    def test_discovered_output_and_opaque_turns(self):
        search = dict(type="tool_search_call", call_id="s", arguments={})
        fn = dict(type="function", name="read", output_schema=TEXT)
        found = dict(type="tool_search_output", call_id="s", tools=[fn])
        call = dict(type="function_call", name="read", call_id="a", arguments="{}")
        output = dict(type="function_call_output", output="not JSON")
        self.responses(False, input=[search, found, call, output])
        self.responses(True, input=[search, dict(found, status="incomplete"), call, output])
        self.responses(True, tools=[dict(fn, defer_loading=True)], input=[call, output])
        self.responses(True, tools=[fn], input=[call, output], previous_response_id="resp_before")
        for key in ("name", "namespace"):
            req = dict(input=[dict(call, **{key: []}), output], tools=[fn])
            self.assertTrue(list(self.routes["responses"].iter_errors(req)))

    def test_parallel_custom_search_and_steering(self):
        call = dict(type="custom_tool_call", call_id="write", name="save", input="raw")
        output = dict(type="custom_tool_call_output", call_id="write", output="ok")
        user = dict(role="user", content="steer")
        search = dict(type="tool_search_call", call_id="s", arguments={})
        found = dict(type="tool_search_output", call_id="s", tools=[])
        self.responses(True, input=[search, call, user, found, output])
        self.responses(True, input=[search, call, output, found])
        self.responses(True, input=[dict(search, status=None), dict(found, status=None)])
        for bad in ([call, dict(output, type="function_call_output")],
                    [call, dict(user, role="developer"), output],
                    [call, user, search, found, output],
                    [call, output, dict(search, call_id="write"), dict(found, call_id="write")]):
            self.responses(False, input=bad)
        server = dict(search, call_id=None, execution="server")
        reply = dict(found, call_id=None, execution="server")
        self.responses(True, input=[call, server, server, reply, output, reply])

    def test_pending_async_arguments_keep_exact_numbers_and_historical_errors(self):
        call = dict(type="function_call", name="read", call_id="r", **{"async": True})
        result = dict(type="function_call_output", call_id="r", output="invalid")
        self.responses(True, input=[dict(call, arguments='{"n":1e9999}')])
        for args in ("[]", '{', '{"a":1,"a":0}', '{"x":NaN}', '{"x":' + "["*65 + "]"*65 + "}"):
            self.responses(False, input=[dict(call, arguments=args)])
            self.responses(True, input=[dict(call, arguments=args),
                                         dict(role="user", content="next"), result])

    def test_computer_declarations_and_public_selection(self):
        modern = dict(type="computer")
        preview = dict(type="computer_use_preview", display_width=Decimal("800"),
                       display_height=600, environment="browser")
        selected = dict(type="computer_use_preview")
        alias = dict(type="function", name="q4t_builtin_computer")
        local = dict(type="local_shell")
        for tool, ref, wrong in ((modern, modern, selected), (preview, selected, modern)):
            self.responses(True, tools=[tool], tool_choice=ref)
            self.responses(True, tools=[tool], tool_choice="required")
            self.responses(False, tools=[tool, tool])
            self.responses(False, tools=[tool, local], tool_choice=wrong)
            self.responses(False, tools=[tool, local], tool_choice=alias)
            self.responses(True, tools=[tool, alias], tool_choice=alias)
            for entries, ok in (([ref], True), ([ref, ref], False), ([wrong], False), ([alias], False)):
                self.responses(ok, tools=[tool], tool_choice=dict(
                    type="allowed_tools", mode="required", tools=entries))
        self.responses(False, tools=[modern, preview])
        self.responses(False, tool_choice=modern)
        self.responses(False, tools=[dict(modern, display_width=1)])
        for invalid in (0, True, -1, None, [], 2**53, Decimal("1.00000000000000001")):
            self.responses(False, tools=[dict(preview, display_width=invalid)])
        self.responses(False, tools=[dict(preview, environment="other")])
        update = dict(type="additional_tools", role="developer", tools=[dict(preview, display_width=1)])
        self.responses(True, tools=[preview], input=[update], tool_choice=selected)
        self.responses(False, tools=[modern], input=[update])
        self.responses(True, tools=[modern, dict(type="function", name="查询", strict=False)])

    def test_computer_history_keeps_its_original_actions_and_checks(self):
        move = dict(type="move", x=Decimal("5.0"), y=2**53-1)
        check = dict(id="a", code="confirm", message="Review the action")
        call = dict(type="computer_call", id="cu", call_id="c", status="completed",
                    actions=[move, dict(type="wait")], pending_safety_checks=[check, dict(id="b")])
        screen = dict(type="computer_screenshot", file_id="file_1")
        result = dict(type="computer_call_output", call_id="c", output=screen,
                      acknowledged_safety_checks=[dict(id="b"), dict(id="a", code="confirm")])
        other = dict(type="function_call", call_id="f", name="read", arguments="{}")
        text = dict(type="function_call_output", call_id="f", output="ok")
        self.responses(True, input=[other, call, result, text])
        self.responses(False, input=[other, call, dict(result, call_id="f"), text])
        self.responses(False, input=[call, dict(text, call_id="c")])
        self.responses(False, input=[call])
        self.responses(False, input=[result])
        self.responses(False, input=[call, result, result])
        self.responses(False, input=[call, dict(result, call_id="cu")])
        self.responses(False, input=[call, dict(result, status="incomplete")])
        single = dict(call, action=move)
        del single["actions"]
        self.responses(True, input=[single, result], tools=[dict(type="computer_use_preview",
                       display_width=3, display_height=3, environment="linux")])
        for bad in (dict(call, status="incomplete"), dict(call, actions=[]),
                    dict(call, action=move), dict(call, pending_safety_checks=[check, check]),
                    dict(call, pending_safety_checks=[dict(id="界"*342)]),
                    dict(call, id="cu bad"), dict(call, call_id="a"*129)):
            self.responses(False, input=[bad, result])
        for action in (dict(move, x=-1), dict(move, y=2**53), dict(move, x=Decimal("0.00001")),
                       dict(type="keypress", keys=[]), dict(type="keypress", keys=[""]),
                       dict(type="drag", path=[]), dict(type="drag", path=[dict(x=-1, y=2)]),
                       dict(type="scroll", x=0, y=0, scroll_x=1.5, scroll_y=0)):
            self.responses(False, input=[dict(call, actions=[action]), result])
        for ack in (None, [], [check], [check, check], [check, dict(id="x")],
                    [dict(id="b"), dict(check, code="changed")],
                    [dict(id="b", message="extra"), check], [dict(id="b"), dict(check, message="bad")]):
            self.responses(False, input=[call, dict(result, acknowledged_safety_checks=ack)])
        self.responses(True, input=[call, dict(result, status=None,
                       acknowledged_safety_checks=[dict(id="a", code=None), dict(id="b")])])

    def test_computer_unknown_parent_and_screenshot_sources(self):
        screenshot = dict(type="computer_screenshot")
        screen = dict(screenshot, image_url="data:image/png;base64,YQ==")
        result = dict(type="computer_call_output", call_id="c", output=screen)
        call = dict(type="computer_call", call_id="c", id="cu", action=dict(type="screenshot"),
                    status="completed", pending_safety_checks=[])
        self.responses(True, input=[call, result])
        self.responses(True, input=[call, dict(result, output=dict(screenshot, file_id="a"*128))])
        for source in (dict(screen, file_id=None), dict(screenshot, image_url=None, file_id="f")):
            self.responses(False, input=[call, dict(result, output=source)])
        for invalid in ("bad id", "a/b", "a"*129):
            self.responses(False, input=[call, dict(result, output=dict(screenshot, file_id=invalid))])
        self.responses(True, input=[dict(id="r"), result])
        self.responses(True, input=[dict(type="item_reference", id="r"), result])
        self.responses(True, conversation="conv_x", input=[result])
        self.responses(True, previous_response_id="resp_x", input=[result])
        request = dict(previous_response_id="resp_x", input=[result])
        self.assertFalse(validate_stored_results(request))
        self.assertTrue(validate_stored_results(request, history=[call]))
        for history in ([], [dict(call, pending_safety_checks=[dict(id="z")])],
                        [call, dict(result, output=screenshot)]):
            with self.assertRaises(ValidationError):
                validate_stored_results(request, history=history)
        other = dict(type="function_call", name="read", call_id="c", arguments="{}")
        self.responses(False, previous_response_id="resp_x", input=[other, result])
        self.responses(False, input=[dict(id="r"), call,
                       dict(type="function_call_output", output="ok", call_id="c")])
        self.responses(False, previous_response_id="resp_x",
                       input=[dict(call, pending_safety_checks=[dict(id="z")]), result])
        for bad in (screenshot, dict(screen, file_id="file_1"), dict(screenshot, file_id=""),
                    dict(screen, image_url="data:image/png;base64,not-base64"),
                    dict(screen, image_url="https://bad host/sample")):
            self.responses(False, previous_response_id="resp_x", input=[dict(result, output=bad)])
        for bad in (dict(result, call_id=[]), dict(result, acknowledged_safety_checks=[dict(id=[])]),
                    dict(result, acknowledged_safety_checks=[dict(id="x"), dict(id="x")]),
                    dict(call, action=[]), dict(call, pending_safety_checks=[None])):
            self.assertTrue(list(self.routes["responses"].iter_errors(
                dict(input=[bad], previous_response_id="resp_x"))))

    def test_computer_trusted_prefix_requires_matching_receipts_across_turns(self):
        check = dict(id="review", code="confirm")
        call = dict(type="computer_call", id="cu", call_id="c", status="completed",
                    action=dict(type="move", x=3, y=9), pending_safety_checks=[check])
        hidden = dict(type="computer_screenshot")
        returned = dict(type="computer_call_output", call_id="c", output=dict(hidden, file_id="f"),
                        acknowledged_safety_checks=[dict(id="review")])
        old = dict(returned, output=hidden)
        answer = dict(type="function_call_output", call_id="c", output="42")
        fn = dict(type="function_call", call_id="c", name="read", arguments="{}")
        later = [dict(fn, call_id="f"), dict(answer, call_id="f")]
        prose = dict(role="assistant", content="The answer is 42")
        parent = dict(previous_response_id="resp_parent")
        for items in ([answer], [dict(answer, type="custom_tool_call_output")], [fn, answer],
                      [prose, returned], later, [dict(returned, output=hidden)]):
            with self.subTest(items=items), self.assertRaises(ValidationError):
                validate_stored_results(dict(parent, input=items), history=[call])
        for bad in (dict(old, acknowledged_safety_checks=[]),
                    dict(old, acknowledged_safety_checks=[dict(check, code="wrong")]),
                    dict(old, output=dict(hidden, image_url="not a URL")),
                    dict(old, output=dict(hidden, file_id="a", image_url="https://example.org"))):
            with self.assertRaises(ValidationError) as raised:
                validate_stored_results(dict(parent, input=later), history=[call, bad])
            self.assertEqual(list(raised.exception.path)[:2], ["history", 1])
        self.assertTrue(validate_stored_results(dict(parent, input=later), history=[call, old]))
        self.assertTrue(validate_stored_results(dict(parent, input=[returned]), history=[call]))
        self.assertFalse(validate_stored_results(dict(parent, input=[answer])))
        self.assertTrue(validate_stored_results(dict(items=[answer]), history=[]))
        shell = dict(type="local_shell_call", id="ls", call_id="other", status="completed",
                     action=dict(type="exec", command=["fixture"], env={}))
        output = dict(type="local_shell_call_output", id="out", call_id="other", output="ok")
        self.responses(False, input=[call, dict(output, call_id="c")])
        self.responses(False, input=[call, dict(shell, call_id="c"), returned, dict(output, call_id="c")])
        self.responses(True, input=[call, shell, returned, output])
        self.responses(True, input=[call, shell, returned,
                       dict(type="local_shell_call_output", id="other", output="ok")])

    def test_client_results_cannot_cross_tool_kinds_or_turns(self):
        patch = dict(type="apply_patch_call", call_id="p", status="completed",
                     operation=dict(type="delete_file", path="notes.md"))
        failed = dict(type="apply_patch_call_output", call_id="p", status="failed", output="absent")
        shell = dict(type="shell_call", call_id="s", action=dict(commands=["read notes"]),
                     status="completed", environment=dict(type="local"))
        received = dict(type="shell_call_output", call_id="s", output=[])
        self.responses(True, input=[patch, shell, received, failed])
        for bad in ([shell, dict(failed, call_id="s")], [patch, dict(received, call_id="p")],
                    [shell, dict(received, status="in_progress")], [patch, failed, failed],
                    [shell, patch, failed, dict(patch, call_id="new"), received, dict(failed, call_id="new")]):
            self.responses(False, input=bad)

    def test_server_resolved_history_and_archive_do_not_require_local_calls(self):
        result = dict(type="function_call_output", output="ok", call_id="pending")
        for prefix in (dict(type="item_reference", id="before"), dict(id="before")):
            self.responses(True, input=[prefix, result])
        self.responses(True, input=[result], previous_response_id="resp_before")
        self.responses(True, input=[result], conversation="conv_before")
        defs = json.loads((build_contract.ROOT/"docs/serve-application-v1.schema.json").read_bytes())["$defs"]
        for kind in ("conversation_create", "conversation_items_create"):
            Validator({"$defs": defs, "$ref": "#/$defs/" + kind}).validate(dict(items=[result]))
        # Even when collecting all shape errors, malformed selectors and
        # IDs must never be used as hash keys or trigger type exceptions.
        for field in ("name", "namespace", "call_id", "caller", "type", "id"):
            malformed = dict(result, **{field: []})
            self.assertTrue(list(self.routes["responses"].iter_errors(dict(input=[malformed]))))

    def test_serialized_mcp_failures_need_a_later_seal_and_valid_error_object(self):
        error = dict(type="mcp_tool_execution_error", content=dict(code="denied"))
        call = dict(type="mcp_call", id="m", server_label="project", name="read",
                    arguments="{}", status="failed", error=json.dumps(error))
        seal = dict(type="compaction", id="seal", encrypted_content="opaque")
        for route in ("responses", "input_tokens", "response_compact",
                      "conversation_create", "conversation_items_create"):
            def valid(items):
                body = dict(items=items) if route.startswith("conversation") else dict(model="cpu", input=items)
                original = json.dumps(body)
                ok = self.routes[route].is_valid(body)
                self.assertEqual(json.dumps(body), original)
                return ok

            with self.subTest(route=route):
                self.assertTrue(valid([dict(call, error=error)]))
                self.assertTrue(valid([call, seal]))
                self.assertTrue(valid([dict(seal, id="first"), call, seal]))
                self.assertFalse(valid([call]))
                self.assertFalse(valid([seal, call]))
                self.assertFalse(valid([dict(call, id="first"), seal, call]))
                self.assertFalse(valid([call, dict(seal, encrypted_content="")]))
                self.assertFalse(valid([dict(call, status="completed"), seal]))
                for raw in ('[]', 'null', 'bad', '{"type":"unknown"}',
                            '{"type":"mcp_tool_execution_error","content":{"x":1,"x":2}}',
                            '{"type":"http_error","message":"bad","code":true}'):
                    self.assertFalse(valid([dict(call, error=raw), seal]), (route, raw))

    def test_mcp_error_storage_budget_is_separate_from_input_resolution(self):
        seal = dict(type="compaction", id="seal", encrypted_content="opaque")
        for depth in (60, 61, 63, 64):
            nested = "[" * depth + "0" + "]" * depth
            call = dict(type="mcp_call", id="m", server_label="project", name="read",
                        arguments="{}", status="failed",
                        error='{"type":"mcp_tool_execution_error","content":' + nested + '}')
            items = [call, seal]
            self.assertEqual(self.routes["responses"].is_valid(dict(model="cpu", input=items)), depth <= 63)
            self.assertEqual(self.routes["conversation_items_create"].is_valid(dict(items=items)),
                             depth <= 60)

    def test_discovery_uses_call_ownership_and_only_completed_results(self):
        fn = dict(type="function", name="read")
        search = dict(type="tool_search", execution="client")
        call = dict(type="tool_search_call", call_id="s", arguments={})
        result = dict(type="tool_search_output", call_id="s", tools=[fn])
        progress = dict(result, status="in_progress")
        server = dict(type="tool_search_call", execution="server", arguments={})
        returned = dict(type="tool_search_output", execution="server", tools=[fn])
        for rows in ([call, result], [call, progress, result], [server, returned],
                     [call, server, returned, result]):
            self.responses(True, input=rows, tools=[search], tool_choice=fn)
        for rows in ([call], [result], [result, call], [call, progress], [server, result],
                     [call, returned], [server, dict(returned, call_id="s")],
                     [call, result, result], [call, result, call, result],
                     [dict(call, call_id="文"*86), dict(result, call_id="文"*86)]):
            self.responses(False, input=rows, tools=[search])
        incomplete = [call, dict(result, status="incomplete")]
        self.responses(True, input=incomplete)
        self.responses(False, input=incomplete, tools=[search], tool_choice=fn)
        self.responses(False, tools=[search, search])
        self.responses(True, tools=[search], tool_choice="required")
        self.responses(False, tools=[dict(search, parameters={"$ref": "#/bogus"})])
        self.responses(True, tools=[dict(search, parameters=True)])

    def test_additional_tools_merge_without_replacing_siblings(self):
        fn = dict(type="function", name="read")
        other = dict(fn, name="write")
        custom = dict(fn, type="custom")
        group = dict(type="namespace", name="project", description="Docs", tools=[fn])
        def add(*tools):
            return dict(type="additional_tools", role="developer", tools=list(tools))
        loaded = add(dict(group, tools=[other]))
        for choice in (fn, other, dict(fn, name="project.read")):
            self.responses(True, input=[loaded], tools=[group], tool_choice=choice)
        self.responses(False, input=[add(custom)], tools=[fn], tool_choice=fn)
        self.responses(True, input=[add(custom)], tools=[fn], tool_choice=custom)
        self.responses(False, input=[add(fn, custom)])
        self.responses(False, input=[add(dict(fn, allowed_callers=["programmatic"]))],
                       tools=[fn], tool_choice=fn)
        self.responses(False, input=[add(other)], tools=[dict(fn, defer_loading=True)], tool_choice=fn)
        self.responses(True, input=[add(dict(fn, defer_loading=True))], tool_choice=fn)
        self.responses(False, input=[add(dict(fn, parameters=MISSING, strict=True))])
        self.responses(False, input=[add(dict(group, tools=[dict(fn, strict=True, parameters=MISSING)]))])
        self.responses(False, input=[add(dict(group, name="b"))], tools=[group], tool_choice=fn)
        self.responses(False, input=[add(group)], tool_choice=dict(type="allowed_tools", mode="auto",
                       tools=[fn, dict(fn, name="project.read")]))

    def test_unresolved_history_does_not_assume_an_empty_server_catalog(self):
        fn = dict(type="function", name="read")
        result = dict(type="tool_search_output", call_id="s", tools=[fn])
        for ref in (dict(id="item"), dict(type="item_reference", id="item"),
                    dict(type=None, id="item")):
            self.responses(True, input=[ref], tool_choice=fn)
            self.responses(True, input=[ref, result], tool_choice=fn)
        self.responses(True, previous_response_id="resp_prior", input=[result], tool_choice=fn)
        self.responses(True, conversation="conv_docs", input=[result], tool_choice=fn)

    def test_result_declarations_support_open_values_and_local_references(self):
        fn = dict(type="function", name="read", strict=True, parameters=closed())
        for value in (None, {}, dict(type="integer"), dict(items=False),
                      dict(anyOf=[True, False]), dict(type="object", required=["new"]),
                      {"$defs": {"leaf": False}, "$ref": "#/$defs/leaf"},
                      dict(additionalProperties={"type": "string"})):
            self.responses(True, tools=[dict(fn, output_schema=value)])
        for value in (False, {"$ref": "#"}, dict(type="unknown"), dict(enum=[0, 0.0]),
                      dict(additionalProperties={"$ref": "#/missing"}), dict(minItems=3, maxItems=1)):
            self.responses(False, tools=[dict(fn, output_schema=value)])
        self.responses(False, tools=[dict(fn, parameters=dict(type="integer"))])

    def test_archival_tool_fragments_keep_their_own_contract(self):
        definitions = json.loads((build_contract.ROOT/"docs/serve-application-v1.schema.json").read_bytes())["$defs"]
        fn = dict(type="function", name="read")
        output = dict(type="tool_search_output", call_id="s", tools=[fn])
        bad = dict(output, tools=[dict(fn, output_schema=dict(type="broken"))])
        for name in ("conversation_create", "conversation_items_create"):
            check = Validator({"$defs": definitions, "$ref": "#/$defs/" + name})
            check.validate(dict(items=[output]))
            check.validate(dict(items=[dict(bad, status="incomplete")]))
            self.assertFalse(check.is_valid(dict(items=[bad])))
            check.validate(dict(items=[dict(output, tools=[dict(fn, parameters=MISSING, strict=True)])]))
        # The SDK's returned function still requires the concrete fields.
        self.assertFalse(Validator({"$defs": definitions, "$ref": "#/$defs/input_item"}).is_valid(output))

    def test_item_ids_are_unique_even_with_unresolved_history(self):
        call = dict(type="function_call", name="read", call_id="c", arguments="{}")
        output = dict(type="function_call_output", call_id="c", output='{"id":"c"}')
        ref = dict(type="item_reference", id="c")
        for name in ("responses", "input_tokens", "response_compact",
                     "conversation_create", "conversation_items_create"):
            field = "items" if name.startswith("conversation") else "input"
            reader = self.routes[name]
            defaults = {} if field == "items" else dict(model="q4t")

            def body(*items):
                return dict(defaults, **{field: list(items)})

            reader.validate(body(call, output))
            reader.validate(body(dict(call, id="c"), dict(output, id="C")))
            reader.validate(body(dict(id="a" * 128)))
            for invalid in ("", "a/b", "中", "a\n", "z" * 129, True, []):
                self.assertFalse(reader.is_valid(body(dict(id=invalid))))
            for index, items in ((1, [ref, dict(id="c", type=None)]),
                                 (1, [dict(call, id="c"), dict(output, id="c")]),
                                 (1, [ref, dict(call, id="c"), output]),
                                 (2, [ref, call, dict(output, id="c")])):
                with self.subTest(route=name, items=items):
                    data = body(*items)
                    before = json.dumps(data)
                    pending = list(reader.iter_errors(data))
                    paths = []
                    while pending:
                        error = pending.pop()
                        if error.validator == "x-q4t-history-item-ids":
                            paths.append(list(error.absolute_path))
                        pending.extend(error.context)
                    self.assertIn([field, index, "id"], paths)
                    self.assertEqual(json.dumps(data), before)
        for context in (dict(conversation="conv_1"), dict(previous_response_id="resp_one")):
            self.assertTrue(self.routes["responses"].is_valid(dict(context, input=[ref])))
            self.assertFalse(self.routes["responses"].is_valid(dict(context, input=[ref, ref])))

    def test_message_phase_on_incoming_and_retained_text(self):
        for route in ("responses", "input_tokens", "response_compact",
                      "conversation_create", "conversation_items_create"):
            def check(row):
                request = (dict(items=[row]) if route.startswith("conversation")
                           else dict(model="cpu", input=[row]))
                return self.routes[route].is_valid(request)

            for role in ("assistant", "developer", "system", "user"):
                for phase in (None, "commentary", "final_answer", "other", False):
                    short = dict(role=role, phase=phase, content="792")
                    row = dict(short, type="message", id="msg_a", status="completed",
                               content=[dict(type="input_text", text="792")])
                    valid = phase is None or (role == "assistant" and phase in ("commentary", "final_answer"))
                    with self.subTest(route=route, role=role, phase=phase):
                        self.assertEqual(check(short), valid)
                        self.assertEqual(check(row), valid)
            row = dict(role="assistant", type="message", id="msg_a", status="completed",
                       content=[dict(type="input_text", text="792")], phase="final_answer")
            for patch in (dict(status="unknown"), dict(id="bad/id"), dict(agent=dict(agent_name="x")),
                          dict(content=[dict(type="input_image", image_url="https://example.test/test.png")]),
                          dict(content=row["content"] + [dict(type="refusal", refusal="declined")])):
                self.assertFalse(check(dict(row, **patch)))

    def test_assistant_file_history_requires_a_single_source_and_input_parts(self):
        file = dict(type="input_file", filename="note.txt", file_data="QUJD")
        uploaded = dict(type="input_file", file_id="file_1")
        page = dict(type="message", id="msg_1", role="assistant",
                    phase="commentary", status="completed")
        for route in ("responses", "input_tokens", "response_compact",
                      "conversation_create", "conversation_items_create"):
            def valid(parts):
                row = dict(page, content=parts)
                body = (dict(items=[row]) if route.startswith("conversation")
                        else dict(model="cpu", input=[row]))
                return self.routes[route].is_valid(body)

            with self.subTest(route=route):
                self.assertTrue(valid([file]))
                self.assertTrue(valid([uploaded]))
                self.assertTrue(valid([dict(type="input_text", text="notes"), file,
                                       dict(type="input_image", detail="low", file_id="img_1")]))
                for part in (dict(type="input_file"), dict(file, file_id="file_1"),
                             dict(uploaded, file_id="bad/id"), dict(file, file_data="!"),
                             dict(type="output_text", text="no", annotations=[]),
                             dict(type="refusal", refusal="no")):
                    self.assertFalse(valid([file, part]))

    def test_history_images_preserve_roles_and_require_live_sources(self):
        image = dict(type="input_image", detail="low", image_url="data:image/png;base64,YQ==")
        text = dict(type="input_text", text="look")
        for key in ("responses", "input_tokens", "response_compact",
                    "conversation_create", "conversation_items_create"):
            def valid(row):
                body = (dict(items=[row]) if key.startswith("conversation")
                        else dict(model="cpu", input=[row]))
                return self.routes[key].is_valid(body)

            for role in ("user", "system", "developer", "assistant"):
                original = dict(role=role, content=[text, image])
                if role == "assistant":
                    original["phase"] = "commentary"
                page = dict(original, type="message", id="msg_1", status="completed")
                with self.subTest(role=role, route=key):
                    self.assertTrue(valid(original))
                    self.assertTrue(valid(page))
                    self.assertTrue(valid(dict(page, content=[dict(image, file_id="file_a", image_url=None)])))
                    for part in (dict(image, image_url=None), dict(image, file_id="file_b"),
                                 dict(image, detail="bad"), dict(type="input_file"),
                                 dict(type="refusal", refusal="no"),
                                 dict(type="output_text", annotations=[], text="no")):
                        self.assertFalse(valid(dict(page, content=[image, part])))
                    self.assertFalse(valid(dict(page, status="bad")))
                    self.assertFalse(valid(dict(page, id="bad/id")))
                    self.assertFalse(valid(dict(page, agent={"agent_name": "x"})))

    def test_legacy_phase_allowed_only_for_conversation_receipt_lookup(self):
        defs = json.loads((build_contract.ROOT / "docs/serve-application-v1.schema.json").read_bytes())["$defs"]
        for key in ("conversation_create", "conversation_items_create"):
            plain = Draft202012Validator({"$defs": defs, "$ref": "#/$defs/" + key})
            for check in (plain, self.routes[key]):
                for role in ("developer", "user", "system"):
                    for phase in ("commentary", "final_answer"):
                        row = dict(role=role, content="retained", phase=phase)
                        lookup = dict(items=[row], q4t_replay_only=True)
                        with self.subTest(route=key, role=role, phase=phase):
                            check.validate(lookup)
                            self.assertFalse(check.is_valid(dict(items=[row])))
                            for flag in (None, False, 1, "true"):
                                self.assertFalse(check.is_valid(dict(lookup, q4t_replay_only=flag)))
                            for invalid in (dict(row, phase="other"), dict(row, content=1)):
                                self.assertFalse(check.is_valid(dict(lookup, items=[invalid])))
                retained = dict(type="message", role="assistant", status="completed", id="a",
                                content=[dict(type="input_text", text="792")])
                for options in ({}, {"q4t_replay_only": True}):
                    check.validate(dict(items=[retained], **options))
                    self.assertFalse(check.is_valid(dict(items=[dict(retained, id="a\n")], **options)))
                    self.assertFalse(check.is_valid(dict(items=[row] * 21, **options)))

    def test_old_text_metadata_is_only_for_exact_conversation_lookup(self):
        score = dict(token='A', bytes=[256], logprob=1, top_logprobs=[])
        mark = dict(type='file_path', file_id='f', index=2)
        part = dict(type='output_text', text='A', annotations=[mark], logprobs=[score])
        old = dict(type='message', id='a', role='assistant', status='completed', content=[part])
        for name in ('conversation_create', 'conversation_items_create'):
            reader = self.routes[name]
            for value in (part, dict(part, logprobs=[]), dict(part, annotations=[])):
                row = dict(old, content=[value])
                reader.validate(dict(q4t_replay_only=True, items=[row]))
                self.assertFalse(reader.is_valid(dict(items=[row])))
                for flag in (False, None, 'true', 1):
                    self.assertFalse(reader.is_valid(dict(q4t_replay_only=flag, items=[row])))
            for change in (dict(role='user'), dict(phase=False), dict(content=[dict(part, logprobs=[{}])])):
                self.assertFalse(reader.is_valid(dict(q4t_replay_only=True, items=[dict(old, **change)])))
            self.assertFalse(reader.is_valid(dict(q4t_replay_only=True, items=[old, old])))
        for name in ('responses', 'input_tokens', 'response_compact'):
            self.assertFalse(self.routes[name].is_valid(dict(model='cpu', input=[old])))

    def test_agent_history_allows_omitted_scores_without_changing_http_output(self):
        defs = json.loads((build_contract.ROOT/"docs/serve-application-v1.schema.json").read_bytes())["$defs"]
        output = Validator({"$defs": defs, "$ref": "#/$defs/agent_output_message"})
        part = dict(type="output_text", text="中🌱", annotations=[])
        item = dict(id="msg_one", role="assistant", type="message", status="completed",
                    agent=dict(agent_name="reader"), content=[part])
        scored = dict(item, content=[dict(part, logprobs=[])])
        output.validate(scored)
        self.assertFalse(output.is_valid(item))
        pages = Validator({"$defs": defs, "$ref": "#/$defs/agent_history_input_items_list"})
        page = dict(object="list", first_id="msg_one", last_id="msg_one", has_more=False)
        pages.validate(dict(page, data=[scored]))
        self.assertFalse(pages.is_valid(dict(page, data=[item])))
        token = dict(bytes=[97], token="a", top_logprobs=[])
        for key in ("responses", "input_tokens", "response_compact"):
            reader = self.routes[key]
            for message in (item, scored):
                reader.validate(dict(model="cpu", input=[message]))
            self.assertFalse(reader.is_valid(dict(model="cpu", input=[item, scored])))
            for change in (dict(logprobs=None), dict(logprobs=[{}]),
                           dict(logprobs=[dict(token, logprob=1)]),
                           dict(logprobs=[dict(token, logprob=1.0)]),
                           dict(annotations=[dict(type="file_path", file_id="f", index=3)])):
                invalid = dict(item, content=[dict(part, **change)])
                self.assertFalse(reader.is_valid(dict(model="cpu", input=[invalid])))

    def test_history_citations_use_each_original_output_text(self):
        path = dict(type='file_path', file_id='f', index=0)
        file = dict(type='file_citation', file_id='f', filename='doc', index=3)
        url = dict(type='url_citation', title='source', url='doc:source', start_index=2, end_index=3)
        box = dict(type='container_file_citation', file_id='f', filename='doc',
                   container_id='owner', start_index=0, end_index=1)
        intro = dict(type='output_text', text='another part', annotations=[])
        cited = dict(type='output_text', text='e\u0301🌱', annotations=[path, file, url, box])
        message = dict(id='msg_one', type='message', role='assistant', status='completed',
                       content=[intro, cited])
        for name in ('responses', 'input_tokens', 'response_compact',
                     'conversation_create', 'conversation_items_create'):
            field = 'items' if name.startswith('conversation') else 'input'
            body = {field: [dict(role='user', content='question'), message]}
            if field == 'input':
                body['model'] = 'cpu'
            reader = self.routes[name]
            original = json.dumps(body)
            reader.validate(body)
            for index, key, value in ((0, 'index', 4), (1, 'index', 4), (2, 'end_index', 4),
                                      (2, 'end_index', 2), (3, 'start_index', 4),
                                      (3, 'end_index', 4)):
                bad = json.loads(original)
                bad[field][1]['content'][1]['annotations'][index][key] = value
                with self.subTest(route=name, index=index, key=key, value=value):
                    pending = list(reader.iter_errors(bad))
                    paths = []
                    while pending:
                        error = pending.pop()
                        if error.validator == 'x-q4t-history-citations':
                            paths.append(list(error.absolute_path))
                        pending.extend(error.context)
                    self.assertIn([field, 1, 'content', 1, 'annotations', index, key], paths)
            self.assertEqual(json.dumps(body), original)

    def test_agent_result_citations_and_opaque_function_payloads(self):
        ref = dict(type='file_citation', file_id='f', filename='a', index=1)
        part = dict(type='output_text', text='🌱', annotations=[ref])
        item = dict(type='multi_agent_call_output', action='list_agents', call_id='ac', output=[part])
        for name in ('responses', 'input_tokens', 'response_compact'):
            reader = self.routes[name]
            ref['index'] = Decimal('1.0')
            reader.validate(dict(model='cpu', input=[item]))
            for invalid in (2, True, None, Decimal('0.99999999999999999999'), []):
                ref['index'] = invalid
                self.assertFalse(reader.is_valid(dict(model='cpu', input=[item])))
        # Never parse strings or infer claims about data supplied by a function.
        output = dict(type='function_call_output', call_id='c', output=json.dumps(item))
        self.routes['conversation_items_create'].validate(dict(items=[output]))
        self.routes['conversation_create'].validate(dict(items=None))

    def test_response_and_conversation_sources_have_single_live_selector(self):
        image = dict(type='input_image', detail='auto')
        file = dict(type='input_file')
        remote = 'https://example.invalid/pic?who=@'
        good = [dict(image, file_id='file_1', image_url=None),
                dict(image, file_id=None, image_url=remote),
                dict(image, image_url='data:image/png;base64,YQ=='),
                dict(file, file_data='data:text/plain;charset=utf-8;base64,YQ==', file_id=None),
                dict(file, file_id='file_a', filename='笔记.txt'), dict(file, file_url=remote)]
        bad = [image, dict(image, image_url=None, file_id=None),
               dict(image, file_id='file', image_url=remote),
               dict(image, image_url='https://user@example.invalid/image'),
               dict(image, image_url='AB=='), dict(image, file_id='../file'),
               file, dict(file, file_id=None), dict(file, file_data=None, file_id='file'),
               dict(file, file_data='YQ==', file_url=remote), dict(file, file_url='file:///a'),
               dict(file, file_url='https://x/a b'), dict(file, file_data='YQ='),
               dict(file, file_data='data:text/plain;charset=ascii;base64,YQ=='),
               dict(file, filename='图'*342, file_id='file')]
        for name in ('responses', 'response_compact', 'input_tokens',
                     'conversation_create', 'conversation_items_create'):
            key = 'items' if name.startswith('conversation') else 'input'
            defaults = {'model':'q4t'} if name=='response_compact' else {}
            for part in good + bad:
                with self.subTest(route=name, part=part):
                    body = dict(defaults, **{key:[dict(role='user', content=[part])]})
                    self.assertEqual(self.routes[name].is_valid(body), part in good)

    def test_media_sources_only_constrain_submitted_content_and_tool_results(self):
        defs = json.loads((build_contract.ROOT/'docs/serve-application-v1.schema.json').read_bytes())['$defs']
        def check(name):
            return Validator({'$defs':defs, '$ref':'#/$defs/'+name})

        hidden = dict(type='input_image', detail='auto', image_url=None)
        visible = dict(hidden, image_url='https://example.invalid/photo')
        row = dict(type='message', role='user', id='msg_1', status='completed', content=[hidden])
        check('conversation_item').validate(row)
        for name in ('response_request_item', 'conversation_write_item'):
            validator = check(name)
            self.assertFalse(validator.is_valid(row))
            validator.validate(dict(row, content=[visible]))
            validator.validate(dict(type='item_reference', id='msg_1'))
            for kind in ('function_call_output', 'custom_tool_call_output'):
                tool = dict(type=kind, call_id='a', output=[visible])
                validator.validate(tool)
                self.assertFalse(validator.is_valid(dict(tool, output=[hidden])))
                validator.validate(dict(tool, output=json.dumps([hidden])))

    def test_only_message_urls_can_be_hidden_on_stored_media_pages(self):
        defs = json.loads((build_contract.ROOT/'docs/serve-application-v1.schema.json').read_bytes())['$defs']
        image = dict(type='input_image', detail='auto')
        hidden = dict(image, image_url=None)
        visible = dict(image, image_url='https://example.invalid/1')
        file = dict(type='input_file', file_id='file_a')

        for route in ('conversation_item', 'conversation_items', 'input_items_list',
                      'agent_history_input_items_list'):
            validator = Validator({'$defs':defs, '$ref':'#/$defs/'+route})

            def accepted(row):
                if route == 'conversation_item':
                    return validator.is_valid(row)
                return validator.is_valid(dict(object='list', first_id='a', last_id='a',
                                               data=[row], has_more=False))

            row = dict(type='message', id='a', role='user', status='completed')
            with self.subTest(route=route):
                for part in (hidden, dict(hidden, file_id=None), dict(hidden, file_id='file_a'),
                             visible, file):
                    self.assertTrue(accepted(dict(row, content=[part])))
                for part in (image, dict(hidden, file_id='invalid/file'),
                             dict(visible, file_id='duplicate'), dict(file, file_data='AB=='),
                             dict(type='input_file', file_url='file:///private')):
                    self.assertFalse(accepted(dict(row, content=[visible, part])))
                for kind in ('function_call_output', 'custom_tool_call_output'):
                    tool = dict(type=kind, id='a', call_id='t', status='completed')
                    if kind == 'custom_tool_call_output' and route.startswith('conversation'):
                        del tool['status']
                    self.assertTrue(accepted(dict(tool, output=[visible, file])))
                    self.assertTrue(accepted(dict(tool, output=json.dumps([hidden]))))
                    self.assertFalse(accepted(dict(tool, output=[hidden])))
                    self.assertFalse(accepted(dict(tool, output=[dict(type='input_file')])))

    def test_public_approval_alias_must_match_on_single_items_and_pages(self):
        defs = json.loads((build_contract.ROOT/'docs/serve-application-v1.schema.json').read_bytes())['$defs']
        approval = dict(type='mcp_approval_response', id='r', approve=False,
                        request_id='target', approval_request_id='target')
        for route in ('conversation_item', 'conversation_items', 'conversation_append',
                      'input_items_list', 'agent_history_input_items_list'):
            single = route == 'conversation_item'
            reader = Validator({'$defs':defs, '$ref':'#/$defs/'+route})
            for target in ('target', 'other'):
                row = dict(approval, request_id=target)
                value = row if single else dict(object='list', first_id='r', last_id='r',
                                                data=[row], has_more=False)
                errors = list(reader.iter_errors(value))
                expected = [] if target == 'target' else [['request_id'] if single else ['data',0,'request_id']]
                self.assertEqual([list(err.path) for err in errors], expected, route)

    def test_item_pages_bind_both_cursors_and_append_has_no_next_page(self):
        defs = json.loads((build_contract.ROOT/'docs/serve-application-v1.schema.json').read_bytes())['$defs']
        bundle = json.loads((build_contract.ROOT/'docs/serve-openapi-bundle-v1.json').read_bytes())
        path = bundle['paths']['/v1/conversations/{conversation_id}/items']
        for method, name in [('get', 'conversation_items'), ('post', 'conversation_append')]:
            media = path[method]['responses']['200']['content']['application/json']
            self.assertEqual(media['schema']['$ref'].split('/')[-1], name)

        def row(name):
            return dict(type='message', role='user', id=name, status='completed',
                        content=[dict(type='input_text', text='note')])

        empty = dict(object='list', data=[], first_id='', last_id='', has_more=False)
        page = dict(empty, data=[row('a'), row('b')], first_id='a', last_id='b')
        for route in ('conversation_items', 'conversation_append', 'input_items_list',
                      'agent_history_input_items_list'):
            validator = Validator({'$defs':defs, '$ref':'#/$defs/'+route})
            append = route == 'conversation_append'
            with self.subTest(route=route):
                validator.validate(empty)
                validator.validate(page)
                validator.validate(dict(page, data=[row('b'), row('a')], first_id='b', last_id='a'))
                self.assertEqual(validator.is_valid(dict(page, has_more=True)), not append)
                for wrong in (dict(empty, has_more=True), dict(empty, first_id=None),
                              dict(empty, last_id='x'), dict(page, first_id='b'),
                              dict(page, last_id='a'), dict(page, data=[row('a'), row('a'), row('b')]),
                              dict(page, data=[row('a'), row('bad/id'), row('b')])):
                    self.assertFalse(validator.is_valid(wrong))
                limit = 20 if append else 100
                rows = [row(str(i)) for i in range(limit + 1)]
                validator.validate(dict(page, data=rows[:-1], first_id='0', last_id=str(limit - 1)))
                self.assertFalse(validator.is_valid(dict(page, data=rows, first_id='0', last_id=str(limit))))

    def test_conversation_results_use_archival_rules(self):
        fn = dict(type="function", name="read", output_schema=TEXT)
        custom = dict(type="custom", name="read")
        decl = dict(type="additional_tools", role="developer", tools=[fn])
        call = dict(type="function_call", name="read", call_id="first", arguments="{}")
        result = dict(type="function_call_output", call_id="first", output="7")
        good = dict(result, output='"docs"')
        for route in ("conversation_create", "conversation_items_create"):
            check = self.routes[route]
            for items in ([result], [call], [call, decl, result], [decl, call, good],
                          [dict(decl, tools=[fn, custom]), call, result],
                          [decl, call, dict(result, output=[dict(type="input_text", text="raw")])]):
                check.validate(dict(items=items))
            for items, index, suffix in [([decl, call, result], 2, "output"),
                                         ([decl, result, call], 1, "output"),
                                         ([call, good, good], 2, "call_id"),
                                         ([call, call, good], 2, "call_id"),
                                         ([call, dict(result, name="other")], 1, "name"),
                                         ([call, dict(result, type="custom_tool_call_output")], 1, "call_id")]:
                with self.assertRaises(ValidationError) as caught:
                    check.validate(dict(items=items))
                error = caught.exception
                if route == "conversation_create":
                    self.assertEqual(error.validator, "anyOf")  # Optional body or null.
                    error, = (e for e in error.context if e.validator == "x-q4t-conversation-tools")
                self.assertEqual(list(error.absolute_path), ["items", index, suffix])
            check.validate(dict(items=[decl, call, result], q4t_replay_only=True))

    def test_saved_results_restore_only_the_original_target(self):
        a = dict(type="function_call", id="fc_a", name="read", call_id="a", arguments="{}")
        b = dict(a, id="fc_b", call_id="b")
        x = dict(type="function_call_output", id="out_a", output="794", status="completed")
        y = dict(x, id="out_b", output=[dict(type="input_text", text="ok")])
        saved = [dict(x, call_id="a"), dict(y, call_id="b")]
        bindings = [(a, dict(type="integer")), (b, TEXT)]
        before = json.dumps([saved, bindings])
        for key in ("responses", "input_tokens", "response_compact",
                    "conversation_create", "conversation_items_create"):
            field = "items" if key.startswith("conversation") else "input"
            reader = self.routes[key]

            def check(*rows, originals=saved, calls=bindings):
                request = {field: [a, b, *rows]}
                if field == "input":
                    request["model"] = "cpu"
                raw = json.dumps(request)
                try:
                    return validate_stored_request(reader, request, outputs=originals,
                                                   bindings=calls, history=[])
                finally:
                    self.assertEqual(json.dumps(request), raw)
                    self.assertEqual(json.dumps([saved, bindings]), before)

            with self.subTest(route=key):
                self.assertTrue(check(y, dict(x, call_id=None, name=None, namespace=None)))
                self.assertTrue(check(*saved))
                self.assertFalse(check(y, x, calls=[]))  # Original output_schema unknown.
                with self.assertRaises(ValidationError) as schema:
                    check(y, x, calls=[(a, TEXT), (b, TEXT)])
                self.assertEqual(list(schema.exception.absolute_path), [field, 3, "output"])
                with self.assertRaises(ValidationError) as repeated:
                    check(x, x)
                if key == "conversation_items_create":
                    self.assertEqual(list(repeated.exception.absolute_path), [field, 3, "id"])
                for conflict in (dict(x, call_id="b"), dict(x, output="0794"),
                                 dict(x, name="read"), dict(x, caller=dict(type="direct")),
                                 dict(x, status="incomplete"), dict(x, type="custom_tool_call_output")):
                    with self.assertRaises(ValidationError) as error:
                        check(y, conflict)
                    self.assertEqual(list(error.exception.absolute_path), [field, 3, "id"])
                with self.assertRaises(ValidationError):
                    check(x, dict(y, output=[dict(type="input_text", text="changed")]))
                if key in ("responses", "input_tokens"):
                    with self.assertRaises(ValidationError):
                        check(x, y, originals=[])
                    with self.assertRaises(ValidationError):
                        check(dict(x, id="new"), dict(y, id="also_new"))
                else:
                    self.assertFalse(check(x, y, originals=[]))

    def test_saved_function_calls_keep_explicit_caller_and_async_fields(self):
        call = dict(type="function_call", id="fc", name="read", call_id="one", arguments="{}")
        saved = dict(type="function_call_output", id="out", call_id="one",
                     output="794", status="completed")
        projected = dict(saved, call_id=None)
        for key in ("responses", "input_tokens", "response_compact",
                    "conversation_create", "conversation_items_create"):
            field = "items" if key.startswith("conversation") else "input"

            def check(item, original):
                body = {field: [item, projected]}
                if field == "input":
                    body["model"] = "cpu"
                return validate_stored_request(self.routes[key], body, outputs=[saved],
                                               history=[], bindings=[(original, None)])

            self.assertTrue(check(call, dict(call, status="completed")))
            for patch in (dict(caller=dict(type="direct")), dict(caller=None), {"async": False}):
                changed = dict(call, **patch)
                self.assertTrue(check(changed, changed))
                self.assertTrue(check(dict(id="fc"), changed))
                for row, original in ((call, changed), (changed, call)):
                    with self.assertRaises(ValidationError) as error:
                        check(row, original)
                    self.assertEqual(list(error.exception.absolute_path), [field, 0, "id"])

    def test_saved_result_context_is_bounded_and_not_a_wire_credential(self):
        item = dict(type="function_call_output", id="out", call_id="first",
                    output="ok", status="completed")
        reader = self.routes["conversation_items_create"]
        request = dict(items=[dict(id="out")])
        self.assertFalse(validate_stored_request(reader, request, outputs=[item]))
        for invalid in (None, {}, dict(item, id="new/invalid"), dict(item, call_id=None),
                        dict(item, call_id=""), dict(item, call_id="a" * 257),
                        dict(item, status=None), dict(item, output=[{}]),
                        dict(item, type="custom_tool_call_output")):
            with self.assertRaises(ValueError):
                validate_stored_request(reader, request, outputs=[invalid])
        for originals in ([item, item], (dict(item, id=str(i)) for i in range(4097))):
            with self.assertRaises(ValueError):
                validate_stored_request(reader, request, outputs=originals)
        with self.assertRaises(ValidationError):
            validate_stored_request(reader, dict(request, outputs=[item]), outputs=[])

    def test_append_distinguishes_absent_and_confirmed_empty_history(self):
        call = dict(type="function_call", name="read", call_id="first", arguments="{}", id="fc_first")
        result = dict(type="function_call_output", output="7")
        request = dict(items=[result])
        self.assertFalse(self.routes["conversation_create"].is_valid(request))
        self.routes["conversation_items_create"].validate(request)
        self.assertFalse(validate_stored_results(request))
        with self.assertRaises(ValidationError):
            validate_stored_results(request, history=[])
        self.assertFalse(validate_stored_results(request, history=[call]))
        self.assertTrue(validate_stored_results(request, history=[call], bindings=[(call, None)]))
        with self.assertRaises(ValidationError):
            validate_stored_results(request, history=[call], bindings=[(call, TEXT)])
        with self.assertRaises(ValidationError):
            validate_stored_results(request, history=[call, dict(call, call_id="second", id="fc_2")])
        with self.assertRaises(ValueError):
            validate_stored_results(request, history=[dict(id="hidden")])
        done = dict(result, call_id="first")
        with self.assertRaises(ValidationError):
            validate_stored_results(dict(items=[done]), history=[call, done])
        active = dict(type="additional_tools", role="developer", tools=[
            dict(type="function", name="read", output_schema=TEXT)])
        fresh = {k: v for k, v in call.items() if k != "id"}
        with self.assertRaises(ValidationError):
            validate_stored_results(dict(items=[fresh, result]), history=[active])

    def test_archival_program_fragment_does_not_authorize_execution(self):
        program = dict(type="program", caller_id="p")
        call = dict(type="function_call", name="read", call_id="first", arguments="{}", caller=program)
        result = dict(type="function_call_output", output="raw", caller=program)
        explicit = dict(result, call_id="first")
        check = self.routes["conversation_create"]
        for output in (result, explicit, dict(explicit, name="archival")):
            request = dict(items=[call, output])
            check.validate(request)
            self.assertFalse(validate_stored_results(request, history=[]))
        self.assertFalse(check.is_valid(dict(items=[call, result, result])))
        self.assertFalse(check.is_valid(dict(items=[call, dict(result, caller=dict(program, caller_id="other"))])))
        self.assertFalse(check.is_valid(dict(items=[dict(call, caller=dict(type="direct")), explicit])))
        saved = dict(call, id="fc_original")
        with self.assertRaises(ValidationError):
            validate_stored_results(dict(items=[explicit]), history=[saved],
                                    bindings=[(saved, dict(type="integer"))])

    def test_import_uses_original_call_record_without_changing_the_request(self):
        call = dict(type="function_call", name="read", call_id="one", arguments="{}", id="fc_first")
        fn = dict(type="function", name="read", output_schema=TEXT)
        result = dict(type="function_call_output", output="792", call_id="one")
        for item in (call, dict(id="fc_first"), dict(type="item_reference", id="fc_first")):
            for request in (dict(input=[item, result], tools=[fn]),
                            dict(items=[dict(type="additional_tools", role="developer", tools=[fn]), item, result])):
                raw = json.dumps(request)
                if "input" in request:
                    self.responses(True, **request)
                else:
                    self.routes["conversation_create"].validate(request)
                self.assertFalse(validate_stored_results(request, history=[]))
                for schema in (None, dict(type="integer")):
                    self.assertTrue(validate_stored_results(request, history=[], bindings=[(call, schema)]))
                with self.assertRaises(ValidationError):
                    validate_stored_results(request, history=[], bindings=[(call, TEXT)])
                self.assertEqual(raw, json.dumps(request))
        body = dict(input=[call, result])
        for patch in (dict(name="changed"), dict(call_id="other"), dict(arguments="changed"), {"async": True}):
            with self.assertRaises(ValidationError):
                validate_stored_results(body, bindings=[(dict(call, **patch), None)])
        with self.assertRaises(ValueError):
            validate_stored_results(body, bindings=[(call, TEXT), (call, None)])
        self.assertFalse(validate_stored_results(dict(body, q4t_replay_only=True), bindings=[(call, TEXT)]))

    def test_responses_disabled_deferred_and_namespaced_strict(self):
        fn = dict(type="function", name="read", parameters=MISSING)
        bad = dict(fn, strict=True)
        group = dict(type="namespace", name="project", description="docs")
        for tool in (bad, dict(bad, defer_loading=True), dict(group, tools=[bad])):
            self.responses(False, tools=[tool], tool_choice="none")
        for tool in (fn, dict(fn, strict=None), dict(fn, strict=False),
                     dict(bad, parameters=None), dict(type="function", name="read"),
                     dict(bad, parameters=closed(), output_schema=MISSING)):
            self.responses(True, tools=[tool])
            self.responses(True, tools=[dict(group, tools=[tool])])
        for params in (2, dict(properties=[])):
            self.responses(False, tools=[dict(group, tools=[dict(fn, parameters=params)])])

    def test_response_format_and_lookup(self):
        spec = dict(type="json_schema", name="answer", schema=MISSING)
        self.responses(True, text=dict(format=spec))
        self.responses(False, text=dict(format=dict(spec, name="x"*65)))
        self.responses(False, text=dict(format=dict(spec, schema={"$ref": "#"})))
        self.responses(False, text=dict(format=dict(spec, strict=True)))
        request = dict(input="read", q4t_replay_only=True, text=dict(format=spec))
        self.routes["responses"].validate(request)
        self.assertFalse(self.routes["input_tokens"].is_valid(request))
        self.assertFalse(self.routes["responses"].is_valid(dict(request, store=False)))
        request["text"]["format"]["strict"] = True
        self.assertFalse(self.routes["responses"].is_valid(request))
        self.routes["input_tokens"].validate(dict(input="x", text=None, tools=None))
        for field in ("text", "tools"):
            self.assertFalse(self.routes["responses"].is_valid(dict(input="x", **{field: None})))

    def test_response_input_defaults_do_not_change_returned_resources(self):
        app = json.loads((build_contract.ROOT / "docs/serve-application-v1.schema.json").read_bytes())
        definitions = app["$defs"]
        def field(name):
            body = definitions[definitions[name]["$ref"].split("/")[-1]]
            return Validator({"$defs": definitions, "allOf": [body["properties"]["tools"]]})
        tool = dict(type="function", name="read", parameters=closed(), strict=True)
        for name in ("response", "response_create", "input_tokens_request"):
            check = field(name)
            check.validate([tool])
            for missing in ("strict", "parameters"):
                value = {k: v for k, v in tool.items() if k != missing}
                self.assertEqual(check.is_valid([value]), name != "response")

    def test_response_inline_tool_selection(self):
        ref = dict(type="function", name="read")
        group = dict(type="namespace", name="a", description="lookup", tools=[ref])
        groups = [group, dict(group, name="b")]
        qualified = dict(ref, name="a.read")
        self.responses(False, tools=groups, tool_choice=ref)
        self.responses(True, tools=groups, tool_choice=qualified)
        self.responses(True, tools=[*groups, ref], tool_choice=ref)
        self.responses(False, tools=[group, group])
        self.responses(False, tools=[dict(group, tools=[ref, dict(ref, type="custom")])])
        self.responses(False, tools=[dict(ref, allowed_callers=["direct", "direct"])])
        for choices in ([], [ref, qualified], [dict(ref, type="custom")]):
            self.responses(False, tools=[group], tool_choice=dict(
                type="allowed_tools", mode="auto", tools=choices))
        # Stored prompts may supply a declaration at expansion time. The
        # count operation has no prompt field.
        request = dict(input="read", tool_choice=ref, prompt=dict(id="docs"))
        self.routes["responses"].validate(request)
        self.assertFalse(self.routes["input_tokens"].is_valid(request))

    def test_response_names_and_compilation(self):
        tool = dict(type="function", name="查询")
        self.responses(False, tools=[tool])
        self.responses(True, tools=[tool], tool_choice="none")
        self.responses(True, tools=[dict(tool, strict=False)])
        self.responses(True, tools=[dict(tool, defer_loading=True)])
        self.responses(True, tools=[dict(tool, name="q4t_ns_查询")])
        self.responses(True, tools=[dict(type="namespace", name="项目", description="",
                                         tools=[tool])], tool_choice=dict(tool, name="项目.查询"))

    def test_responses_infer_from_an_independent_generation_graph(self):
        params = dict(type="object", properties=dict(v=dict(type="array", items=TEXT)))
        tool = dict(type="function", name="查询", parameters=params)
        before = json.dumps(tool)
        for fn in (tool, dict(tool, strict=None), dict(tool, parameters={
                "$ref": "#/$defs/x", "$defs": {"x": params}})):
            self.responses(False, tools=[fn])
            self.responses(True, tools=[fn], tool_choice="none")
        self.assertEqual(json.dumps(tool), before)
        self.responses(True, tools=[dict(tool, strict=False)])
        # An open child stops normalization after its parent has been visited.
        raw = dict(tool, parameters=dict(params, properties=dict(
            x=dict(type="object", additionalProperties=True))))
        before = json.dumps(raw)
        self.responses(True, tools=[raw])
        self.assertEqual(json.dumps(raw), before)
        self.responses(True, tools=[dict(tool, parameters={"$ref": "#"})])

    def test_responses_implicit_limits_precede_tool_selection(self):
        for key in ("minLength", "maxLength", "minItems", "maxItems"):
            leaf = dict(type="array", items=TEXT) if key.endswith("Items") else dict(TEXT)
            params = dict(type="object", properties=dict(value=leaf))
            fn = dict(type="function", name="read", parameters=params)
            leaf[key] = 2147483647
            self.responses(True, tools=[fn])
            leaf[key] += 1
            for tool in (fn, dict(fn, strict=None)):
                before = json.dumps(tool)
                self.responses(False, tools=[tool])
                self.responses(False, tools=[tool], tool_choice="none")
                self.assertEqual(json.dumps(tool), before)
            self.responses(True, tools=[dict(fn, strict=False)])
            self.responses(True, tools=[dict(fn, parameters=dict(params, additionalProperties=True))])
        for accepted, node in ((True, dict(type="number", minLength=2147483648)),
                               (True, dict(type="string", unknown=True, minLength=2147483648)),
                               (False, dict(type="string", minLength=2147483648, unknown=True)),
                               (False, dict(type="string", minLength=2147483648, maxLength=4))):
            self.responses(accepted, tools=[dict(fn, parameters=closed(q=node))])

    def test_responses_program_only_defaults_before_filter(self):
        fn = dict(type="function", name="read", allowed_callers=["programmatic"],
                  parameters=closed(path=dict(type="string", maxLength=2147483648)))
        self.responses(False, tools=[fn])
        self.responses(False, tools=[dict(fn, strict=None)], tool_choice="none")
        self.responses(True, tools=[dict(fn, strict=False)])
        # A hidden strict function is not a reason to compile direct siblings.
        open_fn = dict(type="function", name="lookup", parameters={"$ref": "#/missing"}, strict=False)
        self.responses(True, tools=[open_fn, dict(fn, parameters=closed())])

    def test_responses_implicit_reference_capacity(self):
        for size in (63, 64, 65):
            defs = {str(i): {"$ref": f"#/$defs/{i+1}"} for i in range(size - 1)}
            defs[str(size - 1)] = dict(type="object")
            params = {"$ref": "#/$defs/0", "$defs": defs}
            fn = dict(type="function", name="read", parameters=params)
            self.responses(size < 64, tools=[fn], tool_choice="none")
            self.responses(True, tools=[dict(fn, strict=False)])
        self.responses(True, tools=[dict(fn, parameters={"$ref": "#"})])

    def test_program_tool_selection_requires_enabled_direct_tools(self):
        def allowed(*refs):
            return dict(type="allowed_tools", mode="required", tools=list(refs))

        program = dict(type="programmatic_tool_calling")
        python = dict(type="code_interpreter")
        pytool = dict(python, container=dict(type="auto"))
        for ref, tool, other in ((program, program, pytool), (python, pytool, program)):
            fn = dict(type="function", name=ref["type"])
            change = dict(type="additional_tools", role="developer", tools=[tool])
            for choice in (ref, allowed(ref)):
                self.responses(False, tools=[], tool_choice=choice)
                self.responses(False, tools=[other], tool_choice=choice)
                self.responses(False, tools=[fn], tool_choice=choice)
                self.responses(False, tools=[tool, tool], tool_choice=choice)
                self.responses(True, tools=[tool], tool_choice=choice)
                self.responses(True, tools=[tool, fn], tool_choice=choice)
                self.responses(True, input=[change], tool_choice=choice)
                self.responses(True, previous_response_id="resp_1", tool_choice=choice)
            self.responses(True, tools=[tool, fn], tool_choice=allowed(ref, fn))
            self.responses(False, tools=[tool], tool_choice=allowed(ref, ref))
            self.responses(False, tools=[tool], tool_choice=allowed(ref, fn))
            self.responses(False, conversation="c", tool_choice=allowed(ref, ref))
            self.responses(False, tools=[tool], tool_choice=allowed(dict(ref, description="x")))
        self.responses(True, tools=[program, pytool], tool_choice=allowed(program, python))
        change = dict(type="additional_tools", role="developer", tools=[pytool])
        indirect = dict(pytool, allowed_callers=["programmatic"])
        for choice in (python, allowed(python)):
            self.responses(False, tools=[program, indirect], tool_choice=choice)
            self.responses(True, tools=[indirect], input=[change], tool_choice=choice)
            self.responses(False, tools=[pytool], input=[dict(change, tools=[indirect])], tool_choice=choice)
        self.responses(False, tools=[indirect], tool_choice="required")
        self.responses(True, tools=[program, indirect], tool_choice="required")
        for callers in ([], ["other"], ["direct", "direct"]):
            self.responses(False, tools=[dict(pytool, allowed_callers=callers)])
        for name, valid in (("sample", False), ("cntr_1", True), ("cntr_!", False),
                            ("cntr_" + "a"*123, True), ("cntr_" + "a"*124, False)):
            self.responses(valid, tools=[dict(pytool, container=name)], tool_choice=python)

    def test_program_tool_mixed_selectors_keep_public_names_and_caller_rules(self):
        patch = dict(type="apply_patch")
        for kind in ("function", "custom"):
            public = dict(type=kind, name="apply_patch")
            def allowed(ref):
                return dict(type="allowed_tools", mode="auto", tools=[patch, ref])

            self.responses(True, tools=[public, patch], tool_choice=allowed(public))
            self.responses(False, tools=[patch, public],
                           tool_choice=allowed(dict(public, description="declaration")))
            self.responses(False, tools=[patch, dict(public, allowed_callers=["programmatic"])],
                           tool_choice=allowed(public))
            for name in ("", "<bad>", "a\n", "名"*86):
                self.responses(False, previous_response_id="resp_a",
                               tool_choice=allowed(dict(public, name=name)))
            self.responses(True, previous_response_id="resp_a",
                           tool_choice=allowed(dict(public, name="名"*85 + "a")))
        advisory = dict(type="function", name="read", strict=False, parameters={"$ref": "#/missing"})
        self.responses(True, tools=[dict(type="code_interpreter", container="cntr_test"), advisory])
        self.responses(False, tools=[dict(type="programmatic_tool_calling"), advisory])

    def test_mcp_catalog_cannot_supply_public_program_selections(self):
        server = dict(type="mcp", server_label="project", server_url="https://no-request.invalid/mcp")
        lookup = dict(type="mcp", server_label="project", name="lookup")
        local = dict(type="function", name="task")
        entry = dict(name="lookup", input_schema=dict(
            type="object", properties={}, additionalProperties=False))
        history = [dict(type="mcp_list_tools", id="catalog", server_label="project", tools=[entry]),
                   dict(role="user", content="test")]
        self.responses(True, input=history, tools=[server], tool_choice="required")
        for tool in (dict(type="programmatic_tool_calling"),
                     dict(type="code_interpreter", container={"type": "auto", "memory_limit": None})):
            ref = dict(type=tool["type"])
            for item, valid in ((lookup, True), (local, True),
                                (dict(type="function", name="lookup"), False),
                                (dict(type="custom", name="missing"), False),
                                (dict(type="function", name="q4t_file_search_0"), False)):
                choice = dict(type="allowed_tools", mode="required", tools=[ref, item])
                self.responses(valid, input=history, tools=[tool, server, local], tool_choice=choice)
                self.responses(True, previous_response_id="resp_1", tools=[tool, server],
                               tool_choice=choice)

    def test_mcp_selection_checks_active_server_filters_and_names(self):
        server = dict(type="mcp", server_label="docs", server_url="https://no-request.invalid/mcp")
        ref = dict(type="mcp", server_label="docs")
        lookup = dict(ref, name="lookup")
        fn = dict(type="function", name="lookup")
        read = dict(name="lookup", input_schema={"type": "object"}, annotations={"readOnlyHint": True})
        write = dict(name="edit", input_schema={"type": "object"})
        listed = dict(type="mcp_list_tools", id="dir", server_label="docs", tools=[read, write])
        update = dict(type="additional_tools", role="developer", tools=[dict(server, allowed_tools=["edit"])])
        for selected, ok in ((ref, True), (lookup, True), (dict(ref, name=None), True),
                             (dict(ref, name="other"), False), (dict(lookup, server_label="more"), False),
                             (dict(lookup, name=""), False), (dict(ref, server_label=""), False)):
            for choice in (selected, dict(type="allowed_tools", mode="required", tools=[fn, selected])):
                self.responses(ok, input=[listed], tools=[server, fn], tool_choice=choice)
        for allowed, ok in ((None, True), ([], False), (["edit"], False), (["lookup"], True),
                            (dict(read_only=False), False), (dict(read_only=True), True),
                            (dict(tool_names=["lookup"], read_only=False), False)):
            self.responses(ok, tools=[dict(server, allowed_tools=allowed)], input=[listed],
                           tool_choice=lookup)
        self.responses(False, tools=[server], input=[listed, update], tool_choice=lookup)
        self.responses(True, tools=[server], input=[listed, update], tool_choice=dict(ref, name="edit"))
        self.responses(False, tools=[server], input=[listed, dict(listed, id="next", tools=[write])],
                       tool_choice=lookup)
        self.responses(False, tools=[server], input=[dict(listed, tools=[])], tool_choice="required")
        self.responses(True, tools=[server, fn], input=[dict(listed, tools=[])], tool_choice=fn)
        self.responses(False, tools=[server, server], input=[listed], tool_choice=lookup)
        for callers in ([], ["unknown"], ["direct", "direct"], ["programmatic"]):
            self.responses(False, tools=[dict(server, allowed_callers=callers)], input=[listed],
                           tool_choice=lookup)

    def test_mcp_missing_history_defers_only_unresolved_choices(self):
        ref = dict(type="mcp", server_label="docs")
        named = dict(ref, name="lookup")
        server = dict(ref, server_url="https://no-request.invalid/mcp")
        # A real directory may be fetched later. A name excluded by a
        # supplied filter is already impossible without a parent.
        self.responses(True, tools=[server], tool_choice=named)
        self.responses(True, tools=[dict(server, allowed_tools={"read_only": True})], tool_choice=named)
        restricted = dict(server, allowed_tools=["edit"])
        self.responses(False, tools=[restricted], tool_choice=named)
        self.responses(True, tools=[restricted], previous_response_id="resp_1", tool_choice=named)
        self.responses(True, conversation="c", tool_choice=named)
        self.responses(True, input=[dict(type="item_reference", id="item")], tool_choice=named)
        self.responses(False, tools=[server], tool_choice=dict(ref, server_label="wrong"))
        self.responses(False, tools=[dict(server, defer_loading=True)], tool_choice=named)
        for other in (ref, named, dict(ref, name=None)):
            overlap = dict(type="allowed_tools", mode="auto", tools=[named, other])
            self.responses(False, tools=[server], tool_choice=overlap)
            self.responses(False, previous_response_id="resp_1", tool_choice=overlap)
        self.responses(False, previous_response_id="resp_1", tool_choice=dict(ref, name=""))

    def test_mcp_directory_preserves_exact_numbers(self):
        server = dict(type="mcp", server_label="docs", server_url="https://no-request.invalid/mcp")
        ref = dict(type="mcp", server_label="docs", name="read")
        schema = strict_json('{"type":"object","properties":{"n":{"type":"number",'
                             '"minimum":0.10000000000000001,"maximum":1}}}')
        entry = dict(name="read", input_schema=schema, annotations=strict_json('{"weight":1}'))
        listed = dict(type="mcp_list_tools", id="dir", server_label="docs", tools=[entry])
        self.responses(True, input=[listed], tools=[server], tool_choice=ref)
        self.responses(False, input=[listed], tools=[server], tool_choice=dict(ref, name="other"))
        self.assertEqual(schema["properties"]["n"]["minimum"], Decimal("0.10000000000000001"))
        entry["annotations"]["readOnlyHint"] = Decimal(1)
        self.responses(False, input=[listed], tools=[server], tool_choice=ref)

    def test_mcp_changed_or_failed_directory_allows_discovery(self):
        server = dict(type="mcp", server_label="docs", server_url="https://no-request.invalid/mcp")
        ref = dict(type="mcp", server_label="docs", name="read")
        limited = dict(server, allowed_tools=["old"])
        failed = dict(type="mcp_list_tools", id="dir", server_label="docs", tools=[], error="offline")
        old = dict(failed, id="old", error=None, tools=[dict(name="old", input_schema={"type": "object"})])
        update = dict(type="additional_tools", role="developer", tools=[server])
        for choice in (ref, "required", dict(type="allowed_tools", mode="required", tools=[ref])):
            self.responses(True, input=[old, failed], tools=[server], tool_choice=choice)
            self.responses(False, input=[failed], tools=[dict(server, allowed_tools=[])], tool_choice=choice)
        self.responses(False, input=[failed], tools=[limited], tool_choice=ref)
        self.responses(False, input=[failed, old], tools=[server], tool_choice=ref)
        self.responses(False, input=[dict(failed, tools=old["tools"])], tools=[server], tool_choice=ref)
        self.responses(False, input=[old, update], tools=[server], tool_choice=ref)
        self.responses(True, input=[old, update], tools=[limited], tool_choice=ref)
        self.responses(True, input=[old, update], tools=[dict(server, server_url="https://previous.invalid")],
                       tool_choice=ref)
        self.responses(False, input=[update, old], tools=[limited], tool_choice=ref)
        # The initial declaration need not match a prior operation's
        # private mcpl_ record, even when there is no additional_tools.
        saved = dict(old, id="mcpl_" + "a" * 32)
        self.responses(True, input=[old, saved], tools=[server], tool_choice=ref)
        self.responses(False, input=[saved, old], tools=[server], tool_choice=ref)
        self.responses(False, input=[saved], tools=[limited], tool_choice=ref)
        self.responses(False, input=[dict(saved, tools=old["tools"] * 2)], tools=[server], tool_choice=ref)

    def test_mcp_targets_follow_native_url_and_byte_limits(self):
        ref = dict(type="mcp", server_label="docs")
        server = dict(ref, server_url="https://example.invalid")
        for url in ("http://a", "HTTP://Docs.Example./mcp?a=1", "https://[2001:db8::1]:9443",
                    "https://example.invalid:" + "0" * 4500 + "80", "http://a:65535/x#note"):
            self.responses(True, tools=[dict(ref, server_url=url)], tool_choice=ref)
        for url in ("no-url", "ftp://example.invalid", "http://a..b", "https://[127.0.0.1]",
                    "http://[::1]:", "https://a:0", "https://a:65536", "https://a:123x",
                    "https://abc@example.invalid", "http://a/空", "http://a\\b", "http://a\n"):
            invalid = dict(ref, server_url=url)
            self.responses(False, tools=[invalid], tool_choice=ref)
            self.responses(False, tools=[server], input=[dict(type="additional_tools", role="developer",
                                                               tools=[invalid])])
        for length in (128, 129):
            self.responses(length == 128, tools=[dict(ref, tunnel_id="é" * length)], tool_choice=ref)
        self.responses(True, tools=[dict(ref, connector_id="connector_gmail")])

    def test_mcp_description_and_approval_filter_limits(self):
        tool = dict(type="mcp", server_label="docs", server_url="https://example.invalid")
        for size in (0, 32768, 32769):
            self.responses(size <= 32768, tools=[dict(tool, server_description="é" * size)])
        for mode in ("always", "never"):
            for valid, names in ((True, ["read"] * 256), (True, ["é" * 128]), (True, []),
                                 (False, ["read"] * 257), (False, ["é" * 129]), (False, [""])):
                approval = {mode: dict(tool_names=names)}
                self.responses(valid, tools=[dict(tool, require_approval=approval)])

    def test_mcp_parameters_checked_after_filtering_and_before_choice(self):
        ref = dict(type="mcp", server_label="docs")
        server = dict(ref, server_url="https://example.invalid")
        good = dict(name="read", input_schema={"type": "object", "additionalProperties": True})
        listed = dict(type="mcp_list_tools", id="cat", server_label="docs", tools=[good])
        for invalid in (dict(properties=True), dict(properties={"n": {"$ref": "#/$defs/missing"}}),
                        dict(properties={"n": {"multipleOf": 0}})):
            bad = dict(name="write", input_schema=dict(type="object", **invalid))
            both = dict(listed, id="both", tools=[good, bad])
            self.responses(False, tools=[server], input=[both], tool_choice=dict(ref, name="read"))
            self.responses(False, tools=[server], input=[both], tool_choice="none")
            self.responses(True, tools=[dict(server, allowed_tools=["read"])], input=[both], tool_choice=ref)
            self.responses(True, tools=[server], input=[both, listed])
            self.responses(False, tools=[server], input=[listed, both])
            # Neither a changed declaration nor a privately issued catalog
            # guarantees which input schemas the server will bind.
            replacement = dict(server, server_url="https://another.invalid")
            change = dict(type="additional_tools", role="developer", tools=[replacement])
            self.responses(True, tools=[server], input=[both, change])
            self.responses(True, tools=[server], input=[dict(both, id="mcpl_" + "1" * 32)])

    def test_mcp_expansion_budget_counts_filtered_tools(self):
        tool = dict(type="mcp", server_label="docs", server_url="https://no-request.invalid/mcp")
        items = [dict(name="op"+str(i), input_schema={"type": "object"}) for i in range(129)]
        for size, allowed, ok in ((128, None, True), (129, None, False), (129, ["op0"], True)):
            catalog = dict(type="mcp_list_tools", id="dir", server_label="docs", tools=items[:size])
            self.responses(ok, tools=[dict(tool, allowed_tools=allowed)], input=[catalog])

    def test_search_tool_selection_expands_only_the_declared_family(self):
        def allowed(*refs):
            return dict(type="allowed_tools", mode="required", tools=list(refs))

        groups = (("web_search", "web_search_2025_08_26"),
                  ("web_search_preview", "web_search_preview_2025_03_11"),
                  ("file_search",))
        for group in groups:
            for kind in group:
                ref = dict(type=kind)
                tool = dict(ref, vector_store_ids=["vs_docs"]) if len(group) == 1 else ref
                named = dict(type="function", name=kind)
                for choice in (ref, allowed(ref)):
                    self.responses(False, tools=[], tool_choice=choice)
                    self.responses(False, tools=[named], tool_choice=choice)
                    self.responses(True, tools=[tool, tool], tool_choice=choice)
                    self.responses(True, conversation="conv_a", tool_choice=choice)
                    self.responses(True, input=[dict(id="ref")], tool_choice=choice)
                for family in groups:
                    for variant in family:
                        other = dict(type=variant)
                        self.responses(family == group, tools=[tool], tool_choice=other)
                        self.responses(family == group, tools=[tool], tool_choice=allowed(other))
                self.responses(False, tools=[tool], tool_choice=allowed(ref, dict(type=group[0])))
                self.responses(False, previous_response_id="resp_a", tool_choice=allowed(ref, ref))
                self.responses(False, conversation="conv_a", tool_choice=allowed(dict(ref, name=kind)))
                self.responses(False, tools=[tool], tool_choice=allowed(ref, named))
                self.responses(True, tools=[tool, named], tool_choice=allowed(ref, named))
        self.responses(True, tools=[dict(type="web_search"), dict(type="web_search_preview")],
                       tool_choice=allowed(dict(type="web_search_2025_08_26"),
                                           dict(type="web_search_preview_2025_03_11")))

    def test_search_tool_list_members_reuse_direct_selector_shapes(self):
        for mode in ("auto", "required"):
            def selected(item):
                return dict(type="allowed_tools", mode=mode, tools=[item])

            web = dict(type="web_search")
            for item in ({}, dict(type=[]), dict(type=None), dict(type="unknown"),
                         dict(type="web_search_2025_08_25"),
                         dict(type="web_search_preview_2025_03_10"),
                         dict(type="file_search_2026_01_01"), selected(web),
                         dict(type="function", name="read", description="declaration")):
                self.responses(False, tools=[web], tool_choice=selected(item))
                self.responses(False, previous_response_id="resp_a", tool_choice=selected(item))
            for item in (web, dict(type="web_search_2025_08_26"), dict(type="local_shell"),
                         dict(type="function", name="read"), dict(type="custom", name="query"),
                         dict(type="mcp", server_label="docs", name="lookup"),
                         dict(type="programmatic_tool_calling"), dict(type="code_interpreter")):
                self.responses(True, previous_response_id="resp_a", tool_choice=selected(item))

    def test_search_tool_file_store_and_result_limits(self):
        ref = dict(type="file_search")
        ids = ["vs_" + str(i) for i in range(17)]
        for ok, stores in ((True, []), (True, ids[:16]), (False, ids),
                           (False, ids[:1]*2), (False, ["docs"]), (False, ["vs_a\n"]),
                           (True, ["vs_" + "a"*125]), (False, ["vs_" + "b"*126])):
            tool = dict(ref, vector_store_ids=stores)
            self.responses(ok, tools=[tool], tool_choice=ref)
            update = dict(type="additional_tools", role="developer", tools=[tool])
            self.responses(ok, input=[update], tool_choice=ref)
        tool = dict(ref, vector_store_ids=["vs_docs"])
        for limit in (1, 50, Decimal("2.0")):
            self.responses(True, tools=[dict(tool, max_num_results=limit)])
        for invalid in (True, 0, 51, Decimal("1.00000000000000001")):
            self.responses(False, tools=[dict(tool, max_num_results=invalid)])
        for value, ok in ((0, True), (1, True), (-1, False), (Decimal("1.00000000000000001"), False)):
            self.responses(ok, tools=[dict(tool, ranking_options=dict(score_threshold=value))])

    def test_search_tool_limits_do_not_restrict_templates_compaction_or_archives(self):
        defs = json.loads((build_contract.ROOT / "docs/serve-application-v1.schema.json").read_bytes())["$defs"]

        def contract(key):
            return Validator({"$defs": defs, "$ref": "#/$defs/" + key})

        tool = dict(type="file_search", vector_store_ids=["vs_docs"], max_num_results=51)
        add = dict(type="additional_tools", role="developer", tools=[tool])
        call = dict(type="tool_search_call", call_id="s", arguments={})
        result = dict(type="tool_search_output", call_id="s", tools=[tool])
        for items in ([add], [call, result]):
            template = dict(api="realtime", variables={}, request=dict(input=items))
            contract("prompt_create").validate(dict(definition=template))
            contract("prompt_append").validate(dict(definition=template, expected_revision=1))
            contract("prompt_version").validate(dict(
                id="pmpt_example", version="1", object="prompt.version", created_at=1, definition=template))
            for key in ("conversation_create", "conversation_items_create"):
                contract(key).validate(dict(items=items))
            body = dict(model="base", input=items)
            for prefix in ("", "agent_history_"):
                contract(prefix + "response_compact").validate(body)
                for key in ("response_create", "input_tokens_request"):
                    self.assertFalse(contract(prefix + key).is_valid(body))

    def test_search_tool_updates_keep_initial_slots_and_only_activate_completed_results(self):
        defs = json.loads((build_contract.ROOT / "docs/serve-application-v1.schema.json").read_bytes())["$defs"]
        create = Validator({"$defs": defs, "$ref": "#/$defs/agent_history_response_create"})
        for ref in (dict(type="web_search"), dict(type="file_search")):
            tool = dict(ref, vector_store_ids=["vs_docs"]) if ref["type"] == "file_search" else ref
            for enabled in (True, False):
                body = dict(input="read", multi_agent=dict(enabled=enabled), tool_choice=ref)
                self.assertFalse(create.is_valid(dict(body, tools=[])))
                create.validate(dict(body, tools=[tool]))
            public = dict(type="function", name="q4t_" + ref["type"] + "_0")
            self.responses(True, tools=[tool, public], tool_choice=public)
            self.responses(False, tools=[dict(tool, defer_loading=True)], tool_choice=ref)
            call = dict(type="tool_search_call", call_id="s", arguments={})
            result = dict(type="tool_search_output", call_id="s", tools=[tool])
            self.responses(True, input=[call, result], tool_choice=ref)
            self.responses(False, input=[call, dict(result, status="incomplete")], tool_choice=ref)
            change = dict(type="additional_tools", role="developer", tools=[tool, tool])
            self.responses(True, input=[change], tool_choice=ref)
            self.responses(True, tools=[tool]*128, input=[change], tool_choice=ref)
            patch = dict(change, tools=[dict(type="apply_patch")])
            self.responses(False, tools=[tool]*128, input=[patch], tool_choice=ref)
            self.responses(True, tools=[tool]*127, input=[patch], tool_choice=ref)

    def test_shell_and_patch_selectors_require_a_public_direct_slot(self):
        def allowed(*refs):
            return dict(type="allowed_tools", mode="required", tools=list(refs))

        for kind in ("local_shell", "shell", "apply_patch"):
            ref = dict(type=kind)
            tool = dict(ref, environment=dict(type="local")) if kind == "shell" else ref
            named = dict(type="function", name=kind)
            update = dict(type="additional_tools", role="developer", tools=[tool])
            deferred = dict(named, defer_loading=True)
            for choice in (ref, allowed(ref)):
                self.responses(True, tools=[tool], tool_choice=choice)
                self.responses(True, tools=[tool, deferred], tool_choice=choice)
                self.responses(True, input=[update], tool_choice=choice)
                self.responses(False, tools=[named], tool_choice=choice)
                self.responses(False, tools=[tool, tool], tool_choice=choice)
                self.responses(False, tools=[dict(type="computer")], tool_choice=choice)
                self.responses(True, input=[dict(id="ref")], tool_choice=choice)
                self.responses(True, conversation="conv_a", tool_choice=choice)
            self.responses(True, tools=[tool, named], tool_choice=allowed(ref, named))
            self.responses(False, tools=[tool], tool_choice=named)
            self.responses(False, tools=[tool], tool_choice=allowed(ref, ref))
            self.responses(False, input=[dict(id="ref")], tool_choice=allowed(ref, ref))
            self.responses(False, previous_response_id="resp_a",
                           tool_choice=allowed(dict(ref, name=kind)))
            if kind == "local_shell":
                self.responses(False, tools=[dict(tool, allowed_callers=["direct"])])
                continue
            restricted = dict(tool, allowed_callers=["programmatic"])
            for choice in (ref, allowed(ref), "required"):
                self.responses(False, tools=[restricted], tool_choice=choice)
                self.responses(True, tools=[restricted], input=[update], tool_choice=choice)
                self.responses(False, tools=[tool], input=[dict(update, tools=[restricted])],
                               tool_choice=choice)
            for invalid in ([], ["direct", "direct"], ["other"], [[]]):
                self.responses(False, tools=[dict(tool, allowed_callers=invalid)])
            for callers in (None, ["direct"], ["programmatic", "direct"]):
                self.responses(True, tools=[dict(tool, allowed_callers=callers)], tool_choice=ref)

    def test_shell_and_patch_selectors_with_explicit_agent_configuration(self):
        defs = json.loads((build_contract.ROOT / "docs/serve-application-v1.schema.json").read_bytes())["$defs"]
        create = Validator({"$defs": defs, "$ref": "#/$defs/agent_history_response_create"})
        count = Validator({"$defs": defs, "$ref": "#/$defs/agent_history_input_tokens_request"})
        for enabled in (True, False):
            request = dict(input="read", multi_agent=dict(enabled=enabled))
            self.assertFalse(count.is_valid(request))
            self.assertEqual(create.is_valid(dict(request, tool_choice="required")), enabled)
            for kind in ("shell", "apply_patch", "local_shell"):
                ref = dict(type=kind)
                tool = dict(ref, environment=dict(type="local")) if kind == "shell" else ref
                update = dict(type="additional_tools", role="developer", tools=[tool])
                for choice in (ref, dict(type="allowed_tools", mode="required", tools=[ref])):
                    body = dict(request, tool_choice=choice)
                    self.assertFalse(create.is_valid(dict(body, tools=[])))
                    self.assertFalse(create.is_valid(dict(body, tools=[dict(type="computer")])))
                    create.validate(dict(body, tools=[tool]))
                    create.validate(dict(body, input=[update]))
                    create.validate(dict(body, previous_response_id="resp_a"))
                    if kind != "local_shell":
                        indirect = dict(tool, allowed_callers=["programmatic"])
                        self.assertFalse(create.is_valid(dict(body, tools=[indirect])))
                        create.validate(dict(body, tools=[indirect], input=[update]))

    def test_local_shell_choice_is_request_only_and_local_skills_are_bounded(self):
        ref = dict(type="local_shell")
        defs = json.loads((build_contract.ROOT / "docs/serve-application-v1.schema.json").read_bytes())["$defs"]
        response = defs[defs["response"]["$ref"].rsplit("/", 1)[1]]
        output_choice = response["properties"]["tool_choice"]
        wire = Validator({"$defs": defs, **output_choice})
        self.assertFalse(wire.is_valid(ref))
        wire.validate(dict(type="allowed_tools", mode="required", tools=[ref]))
        skill = dict(name="sample", description="fixture", path="docs")
        for count, ok in ((0, True), (200, True), (201, False)):
            local = dict(type="local", skills=[skill]*count)
            self.responses(ok, tools=[dict(type="shell", environment=local)])

    def test_responses_builtin_keeps_direct_function_checks(self):
        fn = dict(type="function", name="read", strict=False, parameters={"$ref": "#/missing"})
        for kind in ("apply_patch", "local_shell"):
            tools = [fn, dict(type=kind)]
            self.responses(True, tools=tools)
            self.responses(False, tools=tools, parallel_tool_calls=False)
            self.responses(False, tools=tools, tool_choice="required")
            self.responses(False, tools=tools, text=dict(format=dict(type="json_object")))
            self.responses(True, tools=tools, tool_choice="none", parallel_tool_calls=False)
            self.responses(True, tools=tools, parallel_tool_calls=False, previous_response_id="resp1")
        for adapter in (dict(type="programmatic_tool_calling"), dict(type="web_search"),
                        dict(type="file_search", vector_store_ids=["vs_docs"])):
            self.responses(False, tools=[fn, adapter])
            self.responses(True, tools=[fn, adapter], tool_choice="none")
            self.responses(True, tools=[dict(fn, parameters=dict(type="object")), adapter])

    def test_responses_strict_adapters_follow_activated_catalog(self):
        fn = dict(type="function", name="查询", strict=False, parameters=dict(type="object"))
        add = dict(type="additional_tools", role="developer", tools=[dict(type="web_search")])
        call = dict(type="tool_search_call", call_id="s", arguments={})
        out = dict(type="tool_search_output", call_id="s", tools=add["tools"])
        for history in ([add], [call, out]):
            self.responses(False, tools=[fn], input=history)
            self.responses(True, tools=[fn], input=history, tool_choice="none")
        self.responses(True, tools=[fn], input=[call, dict(out, status="incomplete")])
        self.responses(True, tools=[fn], input=[
            call, dict(out, status="in_progress"), dict(out, tools=[])])

    def test_responses_compiled_arguments_and_opaque_history(self):
        fn = dict(type="function", name="read", strict=False,
                  parameters={"$ref": "#/$defs/missing"})
        sibling = dict(type="function", name="list", parameters=dict(
            type="object", properties=dict(id=TEXT)))
        self.responses(True, tools=[fn])
        self.responses(True, tools=[fn, dict(sibling, strict=False)])
        self.responses(False, tools=[fn, sibling])
        self.responses(True, tools=[fn, sibling], tool_choice="none")
        self.responses(False, tools=[fn], parallel_tool_calls=False)
        self.responses(False, tools=[fn], text=dict(format=dict(type="json_object")))
        scoped = dict(type="namespace", name="docs", description="help", tools=[fn])
        self.responses(False, tools=[scoped], tool_choice=dict(type="function", name="docs.read"))
        # The server must resolve earlier declarations before deciding whether
        # the caller's function remains active at all.
        self.responses(True, tools=[fn, sibling], previous_response_id="resp_prior")
        self.responses(True, tools=[fn, sibling], input=[dict(type="item_reference", id="msg_1")])
        request = dict(input="read", tools=[fn], q4t_replay_only=True)
        self.routes["responses"].validate(request)
        self.assertFalse(self.routes["responses"].is_valid(dict(request, tool_choice="required")))

    def test_responses_discovery_checks_raw_declarations_before_replacement(self):
        fn = dict(type="function", name="read")
        broken = dict(fn, parameters=dict(properties=dict(v=dict(type="unknown"))))
        deferred = dict(fn, name="other", defer_loading=True)
        group = dict(type="namespace", name="n", description="d", tools=[deferred])
        add = dict(type="additional_tools", role="developer", tools=[fn])
        self.responses(True, tools=[broken], tool_choice="none")
        self.responses(False, tools=[broken, group], tool_choice="none")
        self.responses(False, tools=[broken], input=[add])
        self.responses(False, input=[dict(add, tools=[broken])])
        self.responses(False, tools=[dict(broken, defer_loading=True)])
        self.responses(True, tools=[dict(fn, defer_loading=True, parameters=dict(
            properties=dict(v=True), additionalProperties=True))])
        search = dict(type="tool_search", execution="client")
        unsafe = dict(fn, name="查询", strict=False)
        self.responses(False, tools=[search, unsafe])
        self.responses(True, tools=[search, unsafe], tool_choice="none")
        call = dict(type="tool_search_call", call_id="s", arguments={})
        output = dict(type="tool_search_output", call_id="s", status="incomplete", tools=[broken])
        self.responses(False, input=[call, output])

    def test_response_allowlist_capacity_precedes_catalog_resolution(self):
        # A prompt-supplied catalog is not available to the local checker.
        # The original public list has a fixed limit before expansion.
        refs = [dict(type="function", name="t" + str(i)) for i in range(129)]
        for count in (0, 1, 128, 129):
            choice = dict(type="allowed_tools", mode="auto", tools=refs[:count])
            request = dict(input="read", prompt=dict(id="project"), tool_choice=choice)
            self.assertEqual(self.routes["responses"].is_valid(request), 1 <= count <= 128)
            request.pop("prompt")
            request["previous_response_id"] = "resp_project"
            self.assertEqual(self.routes["input_tokens"].is_valid(request), 1 <= count <= 128)


if __name__ == "__main__":
    unittest.main()

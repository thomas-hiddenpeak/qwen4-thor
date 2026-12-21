"""Additional controls for advisory fallback and native-tool continuations."""
from itertools import product


def deep(depth):
    schema = dict(type="string")
    for _ in range(depth):
        schema = dict(type="object", properties=dict(item=schema))
    return schema


def edges():
    kwargs = dict(type="function", name="lookup", strict=False)
    base = dict(kwargs, parameters=dict(required=["path"]))
    program = dict(type="programmatic_tool_calling")
    for spent, single, forced in product((0, 1), (False, True), (False, True)):
        req = dict(input="read", tools=[program, base], parallel_tool_calls=not single,
                   tool_choice="required" if forced else "auto", max_tool_calls=1)
        yield f"old-program-{spent}-{single}-{forced}", req, spent
    for tag, props in (
            ("missing-items", dict(type="object", properties=dict(q=dict(type="array")))),
            ("unknown", dict(type="object", unknown=True)),
            ("root-cycle", {"$ref": "#"}),
            ("type-clash", dict(type="object", properties=dict(q=dict(type="number", minLength=2)))),
            ("root", dict(type="object", properties=dict(q=dict(type="string")))),
            ("enum", dict(type="object", properties=dict(q=dict(type="string", enum=["x", "y"])))),
            ("defs", {"$ref":"#/$defs/x", "$defs":{"x":dict(type="object")}}),
            ("nested-open", dict(type="object", properties=dict(q=dict(type="object", additionalProperties=True)))),
            ("bad-enum", dict(type="object", properties=dict(q=dict(type="integer", enum=["x"])))),
            ("duplicate-enum", dict(type="object", properties=dict(q=dict(type="integer", enum=[1, 1.0])))),
            ("empty-enum", dict(type="object", properties=dict(q=dict(type="string", enum=[])))),
            ("bad-const", dict(type="object", properties=dict(q=dict(type="number", const=False)))),
            ("bad-length", dict(type="object", properties=dict(q=dict(type="string", minLength=6, maxLength=4)))),
            ("bad-multiple", dict(type="object", properties=dict(q=dict(type="integer", multipleOf=0)))),
            ("hidden-ref", {"$ref":"#/default", "default":dict(type="object")}),
            ("bad-title", dict(type="object", title=1)),
            ("bad-required", dict(type="object", required=["unrelated"])),
            ("union", dict(type="object", properties=dict(q=dict(anyOf=[dict(type="null"),dict(type="integer")])))),
            ("valid-const", dict(type="object", properties=dict(q=dict(type="integer",const=1)))),
            ("valid-length", dict(type="object", properties=dict(q=dict(type="string", minLength=2, maxLength=4)))),
            ("valid-limit", dict(type="object", properties=dict(q=dict(type="integer", multipleOf=2)))),
            ("valid-type-set", dict(type="object", properties=dict(q=dict(type=["string","null"], enum=[None,"a"])))),
            ("bad-def", {"type":"object", "$defs": {"bad":{"type":"array"}}}),
            ("deep", deep(11)),
            ("boundary", deep(10)),
            ("nested-ref", dict(type="object", properties=dict(q={"$ref": "#"})))):
        sibling = dict(type="function", name="other", parameters=props)
        yield tag, dict(input="read", tools=[base, sibling]), 0

    for key, child in (("missing-items", dict(type="array")),
                       ("bad-number", dict(type="string", minimum=3)),
                       ("numeric-bound", dict(type="number", multipleOf=0)),
                       ("empty-enum", dict(type="string", enum=[])),
                       ("bad-length", dict(type="string", minLength=4, maxLength=1))):
        for flag in ("omit", None):
            params = dict(type="object", properties=dict(q=child))
            main = dict(type="function", name="lookup", parameters=params)
            if flag != "omit":
                main["strict"] = flag
            yield f"fallback-{key}-{flag}", dict(input="read", tools=[main]), 0
    for flag in ("omit", None):
        main = dict(type="function", name="lookup",
                    parameters=dict(type="object", properties=dict(q=dict(type="array"))))
        if flag != "omit":
            main["strict"] = flag
        yield f"completion-{flag}", dict(input="read", tools=[main], tool_choice="required"), 0
        main = dict(main, parameters=dict(main["parameters"], required=["q"]))
        yield f"completion-required-{flag}", dict(input="read", tools=[main], tool_choice="required"), 0


def rows():
    for key, req, spent in edges():
        req["input"] = [dict(role="user", content="read")]
        for beta in (False, True):
            yield dict(name=key + ("-beta" if beta else "-ordinary"), request=req, value={},
                       beta=beta, namespace="", spent=spent)


def messages(row):
    program = dict(type="program", id="p1", call_id="parent", code="text(42)", fingerprint="seal")
    result = dict(type="program_output", id="p2", call_id="parent", result="42", status="completed")
    call = dict(type="function_call", id="fc_docs", call_id="call_docs", name="lookup",
                arguments="{}", status="completed")
    output = [program, result, call] if row["spent"] else [call]
    answer = dict(object="response", id="resp_docs", status="completed", output=output)
    return answer, [dict(type="response.completed", sequence_number=6, response=answer)]

"""Inline Responses declaration and tool-selection controls."""


def cases():
    fn = dict(type="function", name="read")
    other = dict(fn, name="other")
    inline = dict(type="object", properties=dict(text=dict(type="string")))
    bad = {"$ref": "#/$defs/missing"}
    invalid = dict(fn, parameters=bad, strict=False)
    disabled = dict(tool_choice="none")
    single = dict(parallel_tool_calls=False)
    mode = dict(text=dict(format=dict(type="json_object")))
    ns = lambda f: dict(type="namespace", name="project", description="docs", tools=[f])
    allow = dict(type="allowed_tools", mode="auto", tools=[other])

    def add(*tools):
        return [dict(type="additional_tools", role="developer", tools=list(tools)),
                dict(role="user", content="read")]

    def load(f):
        return [dict(type="tool_search_call", call_id="s", arguments={}),
                dict(type="tool_search_output", call_id="s", tools=[f]),
                dict(role="user", content="read")]

    for key, params in {
            "missing": bad, "bad-keyword": dict(unknown=True),
            "bad-nested": dict(properties=dict(x=dict(type="text"))),
            "bad-bounds": dict(additionalProperties=dict(minLength=2, maxLength=1)),
            "open": dict(inline, additionalProperties=True),
            "any": dict(properties=dict(x=True)),
            "local": {"$defs": {"x/y": False}, "properties": {"v": {"$ref": "#/$defs/x~1y"}}},
            "recursive": {"additionalProperties": {"$ref": "#"}},
            "implicit": inline,
    }.items():
        f = dict(fn, parameters=params, strict=False)
        for label, flags in [
                ("plain", dict(tools=[f])), ("parallel", dict(tools=[f], parallel_tool_calls=True)),
                ("disabled", dict(tools=[f], **disabled, **mode)),
                ("single", dict(tools=[f], **single)), ("json", dict(tools=[f], **mode)),
                ("force", dict(tools=[f], tool_choice="required")), ("name", dict(tools=[f], tool_choice=fn)),
                ("allowed", dict(tools=[f, dict(other, strict=False)], tool_choice=allow)),
                ("ns", dict(tools=[ns(f)], tool_choice=fn)),
                ("inferred", dict(tools=[f, dict(other, parameters=inline)])),
                ("strict", dict(tools=[f, dict(other, strict=True)])),
                ("custom", dict(tools=[f, dict(other, type="custom")])),
                ("additional", dict(input=add(f), **single)),
                ("replacement", dict(tools=[f], input=add(fn), **single)),
                ("replace-with", dict(tools=[fn], input=add(f), **single)),
                ("deferred", dict(tools=[dict(f, defer_loading=True)], **single)),
                ("discover", dict(input=load(f), tools=[dict(type="tool_search", execution="client")],
                                  **single)),
                ("null", dict(tools=[dict(f, strict=None)], **single)),
                ("omitted", dict(tools=[dict(fn, parameters=params)], **single)),
                ("explicit", dict(tools=[dict(f, strict=True)], **disabled))]:
            yield key + "-" + label, flags
    for key, params in {
            "plain": inline, "empty": dict(type="object"), "null": None,
            "local": {"$defs": {"x/y": inline}, "$ref": "#/$defs/x~1y"},
            "unknown": dict(inline, unknown=True),
            "open": dict(inline, additionalProperties=True),
            "missing": bad, "bad-bound": dict(type="object", minLength=2),
            "array": dict(type="object", properties=dict(x=dict(type="array"))),
            "nested": dict(type="object", properties=dict(x=inline)),
            "reset": dict(inline, required=["foreign"]),
            "boolean": dict(inline, properties=dict(x=True)),
    }.items():
        f = dict(fn, name="查询", parameters=params)
        for label, flags in [
                ("implicit", dict(tools=[f])), ("null", dict(tools=[dict(f, strict=None)])),
                ("false", dict(tools=[dict(f, strict=False)])), ("true", dict(tools=[dict(f, strict=True)])),
                ("none", dict(tools=[f], **disabled)), ("ns", dict(tools=[ns(f)])),
                ("deferred", dict(tools=[dict(f, defer_loading=True)])),
                ("other", dict(tools=[dict(f, name="other"), invalid])),
                ("additional", dict(input=add(f))), ("parallel-null", dict(tools=[f], parallel_tool_calls=None))]:
            yield "names-" + key + "-" + label, flags
    for item in ("tools", "text", "tool_choice"):
        yield "null-" + item, {item: None}
    yield "choice-null", dict(tools=[invalid], tool_choice=None, **single)

    search = dict(type="tool_search", execution="client")
    text = dict(type="string")
    invalid_name = dict(fn, name="查询", strict=False)
    for label, flags in [
            ("deferred-disabled", dict(tools=[dict(invalid, defer_loading=True)], **disabled)),
            ("deferred-sibling", dict(tools=[invalid, dict(other, defer_loading=True)])),
            ("deferred-child", dict(tools=[invalid, ns(dict(other, defer_loading=True))])),
            ("not-deferred", dict(tools=[dict(invalid, defer_loading=False)])),
            ("ns-open", dict(tools=[ns(invalid)])),
            ("ns-closed", dict(tools=[ns(invalid)], **single)),
            ("ns-none", dict(tools=[ns(invalid)], **disabled)),
            ("history-disabled", dict(tools=[invalid], input=add(fn), **disabled)),
            ("history-open", dict(input=add(invalid))),
            ("history-ref", dict(input=add(ns(invalid)))),
            ("history-ref-none", dict(input=add(ns(invalid)), **disabled)),
            ("replaced-unsafe", dict(tools=[invalid_name], input=add(dict(type="custom", name="other")))),
            ("search-unsafe", dict(tools=[invalid_name, search])),
            ("search-unsafe-none", dict(tools=[invalid_name, search], **disabled)),
            ("search-eager", dict(tools=[invalid, search])),
            ("search-none", dict(tools=[invalid, search], **disabled)),
            ("search-incomplete", dict(input=[load(invalid)[0], dict(load(invalid)[1], status="incomplete")])),
            ("search-progress", dict(input=[load(invalid)[0], dict(load(invalid)[1], status="in_progress"),
                                            load(fn)[1]])),
            ("none-sibling", dict(tools=[invalid, other], **disabled)),
            ("advisory-sibling", dict(tools=[invalid, dict(other, strict=False)])),
            ("json-schema", dict(tools=[invalid], text=dict(format=dict(type="json_schema", name="answer",
                schema=dict(inline, additionalProperties=False))))),
            ("text", dict(tools=[invalid], text=dict(format=dict(type="text")))),
            ("nullable-regeneration", dict(tools=[dict(other, parameters=None, strict=None), invalid])),
            ("nonnull-regeneration", dict(tools=[dict(other, parameters=None, strict=False), invalid])),
            ("implicit-required", dict(tools=[dict(fn, parameters=dict(inline, required=[2]))])),
            ("implicit-required-discovery", dict(input=add(dict(fn, parameters=dict(inline, required=[2]))))),
            ("implicit-strict-nested", dict(tools=[invalid, dict(other, parameters=dict(inline,
                properties=dict(values=dict(type="array", items=text))))])),
            ("implicit-open-nested", dict(tools=[invalid, dict(other, parameters=dict(inline,
                properties=dict(values=dict(type="object", additionalProperties=True))))])),
            ("siblings", dict(tools=[invalid, dict(other, parameters={"$ref": "#/$defs/x",
                "$defs": {"x": inline}, "anyOf": [dict(type="object")]})])),
            ("cyclic", dict(tools=[invalid, dict(other, parameters={"$ref": "#"})])),
            ("beta-independent", dict(tools=[dict(fn, parameters=bad, strict=None)], **disabled))]:
        yield "control-" + label, flags


def rows():
    for name, flags in cases():
        req = dict(input="查版本")
        req.update(flags)
        for count in (False, True):
            for beta in (False, True):
                yield name, dict(count=count, beta=beta, body=req)

"""Pre-merge review controls for the published Responses companion."""
from itertools import product


def cases():
    fn = dict(type="function", name="lookup")
    for field, limit, strict, disabled in product(
            ("minLength", "maxLength", "minItems", "maxItems"),
            (2147483647, 2147483648), ("omit", None, False), (False, True)):
        node = dict(type="string") if field.endswith("Length") else dict(type="array", items=dict(type="integer"))
        node[field] = limit
        params = dict(type="object", properties=dict(q=node))
        tool = dict(fn, parameters=params)
        if strict != "omit":
            tool["strict"] = strict
        req = dict(input="q", tools=[tool])
        if disabled:
            req.update(tool_choice="none")
        yield f"{field}-{limit}-{strict}-{disabled}", req
    for kind, params, flags in product(("apply_patch", "local_shell"), ("missing", "open"), (
            {}, dict(parallel_tool_calls=False), dict(tool_choice="required"),
            dict(text=dict(format=dict(type="json_object"))),
            dict(parallel_tool_calls=False, tool_choice="none"))):
        schema = {"$ref": "#/$defs/missing"} if params == "missing" else dict(type="object", additionalProperties=True)
        yield f"{kind}-{params}-{flags}", dict(input="q", tools=[
            dict(fn, parameters=schema, strict=False), dict(type=kind)], **flags)
    for key, schema in (
            ("open", dict(type="object", additionalProperties=True,
                          properties=dict(q=dict(type="string", minLength=2147483648)))),
            ("wrong-type", dict(type="object", properties=dict(q=dict(type="number", minLength=2147483648)))),
            ("bad-key", dict(type="object", invalid=True, properties=dict(q=dict(type="string", minLength=2147483648)))),
            ("wrong-first", dict(type="object", properties=dict(q=dict(type="string", unknown=True, minLength=2147483648)))),
            ("root", dict(type="string", minLength=2147483648)),
            ("fraction", dict(type="object", properties=dict(q=dict(type="string", minLength=2147483648.5)))),
            ("bounds", dict(type="object", properties=dict(q=dict(type="string", minLength=2147483648, maxLength=4)))),
            ("data", dict(type="object", properties=dict(q=dict(type="object", default=dict(minLength=2147483648)))))):
        yield "fallback-" + key, dict(input="q", tools=[dict(fn, parameters=schema)])

    for n in (62, 63, 64, 65):
        defs = {str(k): {"$ref": f"#/$defs/{k + 1}"} for k in range(n - 1)}
        defs[str(n - 1)] = dict(type="object")
        schema = {"$ref": "#/$defs/0", "$defs": defs}
        yield f"chain-{n}", dict(input="q", tools=[dict(fn, parameters=schema)])
    for key, node in (
            ("later", dict(type="string", minLength=2147483648, unknown=True)),
            ("no-items", dict(type="array", maxItems=2147483648)),
            ("untyped", dict(minLength=2147483648)),
            ("untyped-const", dict(minLength=2147483648, const="x")),
            ("bad-ref", {"$ref": "#/missing", "minLength": 2147483648}),
            ("late-ref", {"minLength": 2147483648, "$ref": "#/missing"})):
        params = dict(type="object", properties=dict(q=node))
        yield "order-" + key, dict(input="q", tools=[dict(fn, parameters=params)])


def rows():
    for name, body in cases():
        for count, beta in product((False, True), repeat=2):
            yield name, dict(body=body, count=count, beta=beta)

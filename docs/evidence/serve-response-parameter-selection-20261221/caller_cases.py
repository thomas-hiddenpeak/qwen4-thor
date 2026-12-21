"""Responses caller filtering and strict native adapter controls."""
from itertools import product


def rows():
    for strict, disabled, namespace in product(("omit", None, False), (False, True), (False, True)):
        params = dict(type="object", properties=dict(value=dict(type="string", maxLength=2147483648)))
        fn = dict(type="function", name="lookup", parameters=params, allowed_callers=["programmatic"])
        if strict != "omit":
            fn["strict"] = strict
        group = dict(type="namespace", name="project", description="docs", tools=[fn])
        body = dict(input="q", tools=[group if namespace else fn])
        if disabled:
            body["tool_choice"] = "none"
        for count, beta in product((False, True), repeat=2):
            yield f"program-{strict}-{disabled}-{namespace}", dict(body=body, count=count, beta=beta)
    for kind, missing, disabled in product((
            "programmatic_tool_calling", "file_search", "web_search", "web_search_2025_08_26",
            "web_search_preview", "web_search_preview_2025_03_11"), (False, True), (False, True)):
        params = {"$ref": "#/missing"} if missing else dict(type="object", additionalProperties=True)
        fn = dict(type="function", name="lookup", parameters=params, strict=False)
        other = dict(type=kind)
        if kind == "file_search":
            other["vector_store_ids"] = ["vs_docs"]
        body = dict(input="q", tools=[fn, other])
        if disabled:
            body["tool_choice"] = "none"
        for count, beta in product((False, True), repeat=2):
            yield f"adapter-{kind}-{missing}-{disabled}", dict(body=body, count=count, beta=beta)

"""Activated adapters and pending results using the same function catalog."""
from itertools import product


def rows():
    for kind, key, mode in product((
            "programmatic_tool_calling", "file_search", "web_search", "web_search_2025_08_26",
            "web_search_preview", "web_search_preview_2025_03_11", "apply_patch", "local_shell"),
            ("查询", "lookup"), ("add", "done", "pending", "incomplete", "disabled")):
        fn = dict(type="function", name=key, parameters=dict(type="object"), strict=False)
        other = dict(type=kind)
        if kind == "file_search":
            other["vector_store_ids"] = ["vs_docs"]
        if mode in ("add", "disabled"):
            items = [dict(type="additional_tools", role="developer", tools=[other])]
        else:
            call = dict(type="tool_search_call", call_id="s", arguments={})
            result = dict(type="tool_search_output", call_id="s", tools=[other])
            items = [call, result]
            if mode == "incomplete":
                result["status"] = "incomplete"
            if mode == "pending":
                result["status"] = "in_progress"
                items.append(dict(result, tools=[], status="completed"))
        body = dict(input=[*items, dict(role="user", content="q")], tools=[fn])
        if mode == "disabled":
            body["tool_choice"] = "none"
        for count, beta in product((False, True), repeat=2):
            yield f"{kind}-{key}-{mode}", dict(body=body, count=count, beta=beta)

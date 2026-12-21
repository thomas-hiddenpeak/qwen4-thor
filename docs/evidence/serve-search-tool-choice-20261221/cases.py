"""Request-local declarations only. No search query or hosted execution."""
import json


SEARCH = ("web_search", "web_search_2025_08_26", "web_search_preview",
          "web_search_preview_2025_03_11", "file_search")


def declaration(kind):
    if kind == "file_search":
        return dict(type=kind, vector_store_ids=["vs_docs"])
    return dict(type=kind)


def allowed(*refs):
    return dict(type="allowed_tools", mode="required", tools=list(refs))


def cases():
    for index, kind in enumerate(SEARCH):
        ref = dict(type=kind)
        tool = declaration(kind)
        fn = dict(type="function", name=kind)
        alias = dict(type=SEARCH[index ^ 1]) if index < 4 else ref
        update = dict(type="additional_tools", role="developer", tools=[tool])
        for mode, choice in (("direct", ref), ("allowed", allowed(ref))):
            def row(label, ok, tools, **values):
                request = dict(input="read", tool_choice=choice, tools=tools)
                request.update(values)
                return f"{kind}/{mode}/{label}", ok, request

            yield row("missing", False, [])
            yield row("enabled", True, [tool])
            yield row("twice", True, [tool, tool])
            yield row("function", False, [fn])
            yield row("both", True, [fn, tool])
            yield row("update", True, [], input=[update])
            yield row("extra", False, [tool], tool_choice=(
                dict(ref, name=kind) if mode == "direct" else allowed(dict(ref, name=kind))))
            for other_index, other in enumerate(SEARCH):
                if other == kind:
                    continue
                yield row("against-" + other, index // 2 == other_index // 2,
                          [declaration(other)])
        call = dict(type="tool_search_call", call_id="s", arguments={})
        result = dict(type="tool_search_output", call_id="s", tools=[tool])
        for status, ok in (("completed", True), ("incomplete", False)):
            history = [call, dict(result, status=status)]
            yield f"{kind}/history/{status}", ok, dict(input=history, tools=[], tool_choice=ref)
        for tag, ok, selected, tools in (
                ("repeat", False, allowed(ref, ref), [tool]),
                ("alias-again", False, allowed(ref, alias), [tool]),
                ("with-public", True, allowed(ref, fn), [tool, fn]),
                ("unknown-public", False, allowed(ref, fn), [tool]),
                ("with-shell", True, allowed(ref, dict(type="local_shell")),
                 [tool, dict(type="local_shell")])):
            if tag == "alias-again" and alias == ref:
                continue
            yield f"{kind}/mixed/{tag}", ok, dict(input="read", tools=tools, tool_choice=selected)


if __name__ == "__main__":
    for name, expected, request in cases():
        print(json.dumps(request, separators=(",", ":")))

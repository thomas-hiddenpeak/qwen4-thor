"""Only inert declarations. No interpreter, hosted search or other tool is run."""
import json


def cases():
    for label, tool, private in (
            ("web", dict(type="web_search"), "q4t_web_search_0"),
            ("preview", dict(type="web_search_preview"), "q4t_web_search_0"),
            ("file", dict(type="file_search", vector_store_ids=["vs_docs"]), "q4t_file_search_0")):
        ref = dict(type="function", name=private)
        typed = dict(type=tool["type"])
        ns = dict(type="namespace", name="docs", description="test", tools=[ref])
        suffix = dict(ref, name=private+"_0")
        for variant in ("direct", "allowed"):
            def row(tag, ok, tools, member, update=None):
                choice = member if variant == "direct" else dict(
                    type="allowed_tools", mode="required", tools=[member])
                items = "read" if update is None else [dict(
                    type="additional_tools", role="developer", tools=update)]
                return (f"{label}/{variant}/{tag}", ok,
                        dict(input=items, tools=tools, tool_choice=choice))

            yield row("private", False, [tool], ref)
            yield row("typed", True, [tool], typed)
            yield row("public", True, [tool, ref], ref)
            yield row("private_suffix", False, [tool, ref], suffix)
            yield row("typed_suffix", True, [tool, ref], typed)
            yield row("public_suffix", True, [tool, ref, suffix], suffix)
            yield row("namespace_bare", True, [tool, ns], ref)
            yield row("namespace_full", True, [tool, ns], dict(ref, name="docs."+private))
            yield row("ambiguous", False, [tool, ns, dict(ns, name="more")], ref)
            yield row("global_wins", True, [tool, ns, dict(ns, name="more"), ref], ref)
            yield row("update_private", False, [], ref, [tool])
            yield row("update_public", True, [tool], ref, [ref])
            yield row("update_typed", True, [], typed, [tool])

    for label, callers, valid in (
            ("default", ..., True), ("null", None, True), ("direct", ["direct"], True),
            ("program", ["programmatic"], True), ("both", ["programmatic", "direct"], True),
            ("empty", [], False), ("repeated", ["direct", "direct"], False),
            ("unknown", ["other"], False), ("mixed", ["direct", "other"], False),
            ("string", "direct", False)):
        for pos in ("root", "update"):
            for mode in ("auto", "none"):
                tool = dict(type="code_interpreter", container=dict(type="auto"))
                if callers is not ...:
                    tool["allowed_callers"] = callers
                req = dict(input="read", tools=[tool], tool_choice=mode)
                if pos == "update":
                    req.update(tools=[], input=[dict(type="additional_tools", role="developer",
                                                    tools=[tool])])
                yield f"python/{mode}/{pos}/{label}", valid, req
        tool = dict(type="code_interpreter", container="cntr_sample")
        if callers is not ...:
            tool["allowed_callers"] = callers
        yield f"python/id/{label}", valid, dict(input="read", tools=[tool])


if __name__ == "__main__":
    for _, _, request in cases():
        print(json.dumps(request, separators=(",", ":")))

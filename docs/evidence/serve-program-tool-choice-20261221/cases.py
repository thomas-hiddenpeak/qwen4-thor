"""Non-executing declarations and public selectors for Responses planning."""
import json


def allowed(*refs):
    return dict(type="allowed_tools", mode="required", tools=list(refs))


def cases():
    patch = dict(type="apply_patch")
    program = dict(type="programmatic_tool_calling")
    python = dict(type="code_interpreter")
    for ref, other in ((program, python), (python, program)):
        name = ref["type"]
        tool = dict(ref, container=dict(type="auto")) if ref == python else ref
        second = dict(other, container="cntr_sample") if other == python else other
        update = dict(type="additional_tools", role="developer", tools=[tool])
        fn = dict(type="function", name=name)
        for mode, choice in (("direct", ref), ("allowed", allowed(ref))):
            def row(tag, ok, tools, **more):
                req = dict(input="read", tool_choice=choice, tools=tools)
                req.update(more)
                return f"{name}/{mode}/{tag}", ok, req

            yield row("missing", False, [])
            yield row("declared", True, [tool])
            yield row("twice", False, [tool, tool])
            yield row("function", False, [fn])
            yield row("with-public", True, [fn, tool])
            yield row("different", False, [second])
            yield row("update", True, [], input=[update])
            yield row("updated-again", True, [tool], input=[update])
            invalid = dict(ref, description="test")
            yield row("extra", False, [tool],
                      tool_choice=invalid if mode == "direct" else allowed(invalid))
            if ref == python:
                indirect = dict(tool, allowed_callers=["programmatic"])
                yield row("indirect", False, [indirect])
                yield row("indirect-with-program", False, [indirect, program])
                yield row("open-again", True, [indirect], input=[update])
                yield row("closed", False, [tool], input=[dict(update, tools=[indirect])])
                yield row("by-id", True, [dict(tool, container="cntr_sample")])
                yield row("bad-id", False, [dict(tool, container="sample")])
                yield row("null", True, [dict(tool, allowed_callers=None)])
                yield row("both", True, [dict(tool, allowed_callers=["programmatic", "direct"])])
                yield row("direct", True, [dict(tool, allowed_callers=["direct"])])
                yield row("empty", False, [dict(tool, allowed_callers=[])])
                yield row("repeated", False, [dict(tool, allowed_callers=["direct", "direct"])])
            else:
                yield row("callers", False, [dict(tool, allowed_callers=["direct"])])
        for tag, ok, tools, refs in (
                ("duplicate", False, [tool], [ref, ref]),
                ("two", True, [tool, second], [ref, other]),
                ("missing", False, [patch], [patch, ref]),
                ("with-patch", True, [patch, tool], [patch, ref]),
                ("with-function", True, [tool, fn], [ref, fn])):
            yield f"{name}/mixed/{tag}", ok, dict(input="read", tool_choice=allowed(*refs), tools=tools)

    for kind in ("function", "custom"):
        ref = dict(type=kind, name="apply_patch")
        for label, ok, item in (
                ("public", True, ref), ("extra", False, dict(ref, description="test")),
                ("without-name", False, dict(type=kind)), ("empty", False, dict(ref, name="")),
                ("unknown", False, dict(ref, name="missing")),
                ("wrong-type", False, dict(ref, type="custom" if kind == "function" else "function"))):
            yield f"{kind}/mixed/{label}", ok, dict(
                input="read", tools=[patch, ref], tool_choice=allowed(patch, item))


if __name__ == "__main__":
    for name, expected, request in cases():
        print(json.dumps(request, separators=(",", ":")))

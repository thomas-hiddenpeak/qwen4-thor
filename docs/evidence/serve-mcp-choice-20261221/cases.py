"""Requests using inert public catalogs only. No transport or tool implementation."""
import json


def samples():
    local = dict(type="function", name="lookup")
    server = dict(type="mcp", server_label="project", server_url="https://no-request.invalid/mcp")
    ref = dict(type="mcp", server_label="project")
    lookup, edit = dict(ref, name="lookup"), dict(ref, name="edit")
    schema = dict(type="object", properties={}, additionalProperties=False)
    read = dict(name="lookup", input_schema=schema, annotations=dict(readOnlyHint=True))
    write = dict(name="edit", input_schema=schema)
    directory = dict(type="mcp_list_tools", id="dir_1", server_label="project", tools=[read, write])
    other = dict(server, server_label="second")
    copy = dict(directory, id="dir_2", server_label="second")
    question = dict(role="user", content="test")

    def allowed(*items):
        return dict(type="allowed_tools", mode="required", tools=list(items))

    def request(tools, choice, history):
        return dict(input=[*history, question], tools=tools, tool_choice=choice)

    def update(tool):
        return dict(type="additional_tools", role="developer", tools=[tool])

    for mode in ("direct", "listed", "mixed"):
        def row(label, ok, choice=lookup, decl=server, prior=(directory,)):
            chosen = choice if mode == "direct" else allowed(choice) if mode == "listed" else allowed(local, choice)
            tools = [] if decl is None else [decl]
            if mode == "mixed":
                tools.append(local)
            return f"{mode}/{label}", ok, request(tools, chosen, prior)

        yield row("selected", True)
        yield row("server-wide", True, ref)
        yield row("null-name", True, dict(ref, name=None))
        yield row("no-declaration", False, decl=None)
        yield row("wrong-label", False, dict(lookup, server_label="missing"))
        yield row("wrong-name", False, dict(ref, name="task"))
        yield row("empty-label", False, dict(lookup, server_label=""))
        yield row("empty-name", False, dict(ref, name=""))
        yield row("extra", False, dict(ref, server_url=server["server_url"]))
        yield row("direct-only", True, decl=dict(server, allowed_callers=["direct"]))
        yield row("program-only", False, decl=dict(server, allowed_callers=["programmatic"]))
        yield row("all-callers", True, decl=dict(server, allowed_callers=["programmatic", "direct"]))
        yield row("no-callers", False, decl=dict(server, allowed_callers=[]))
        yield row("allowed", True, decl=dict(server, allowed_tools=["lookup"]))
        yield row("blocked", False, decl=dict(server, allowed_tools=["edit"]))
        yield row("empty-filter", False, ref, dict(server, allowed_tools=[]))
        yield row("only-read", True, decl=dict(server, allowed_tools=dict(read_only=True)))
        yield row("no-read", False, decl=dict(server, allowed_tools=dict(read_only=False)))
        yield row("implicit-write", True, edit, dict(server, allowed_tools=dict(read_only=False)))
        yield row("without-hint", False, edit, dict(server, allowed_tools=dict(read_only=True)))
        yield row("object-names", False, decl=dict(server, allowed_tools=dict(tool_names=["edit"])))
        yield row("intersection", False, ref, dict(server, allowed_tools=dict(
            tool_names=["edit"], read_only=True)))
        yield row("empty", False, ref, prior=[dict(directory, tools=[])])
        yield row("duplicate-entry", False, prior=[dict(directory, tools=[read, read])])
        yield row("superseded", False, prior=[directory, dict(directory, id="dir_2", tools=[write])])
        yield row("latest", True, prior=[dict(directory, id="dir_2", tools=[write]), directory])
        yield row("history", True, decl=None, prior=[update(server), directory])
        yield row("restricted", False, prior=[directory, update(dict(server, allowed_tools=["edit"]))])
        yield row("active", True, decl=dict(server, allowed_tools=["edit"]),
                  prior=[directory, update(server)])
        yield row("deferred", False, decl=dict(server, defer_loading=True))
        yield row("activated", True, decl=dict(server, defer_loading=True), prior=[update(server), directory])

    for name, ok, choice in (
            ("distinct", True, allowed(lookup, edit)), ("duplicate", False, allowed(lookup, lookup)),
            ("overlap", False, allowed(lookup, ref)), ("overlap-null", False, allowed(dict(ref, name=None), edit)),
            ("two-all", False, allowed(ref, dict(ref, name=None))),
            ("independent", True, allowed(lookup, dict(lookup, server_label="second"))),
            ("both-servers", True, allowed(ref, dict(ref, server_label="second")))):
        yield name, ok, request([server, other], choice, [directory, copy])
    yield "duplicate-label", False, request([server, server], lookup, [directory])
    yield "public-only", True, request([server, local], local, [directory])
    yield "required-empty", False, request([server], "required", [dict(directory, tools=[])])
    yield "required-enabled", True, request([server], "required", [directory])
    yield "required-indirect", False, request([dict(server, allowed_callers=["programmatic"])],
                                              "required", [directory])



def capacity():
    server = dict(type="mcp", server_label="p", server_url="https://no-request.invalid/mcp")
    chosen = dict(type="mcp", server_label="p", name="op0")
    local = dict(type="function", name="local")
    schema = dict(type="object", properties={}, additionalProperties=False)
    for count, sibling, filtered, allowed in (
            (127, True, False, True), (128, False, False, True),
            (128, True, False, False), (129, False, False, False),
            (256, True, True, True), (257, False, True, False)):
        tool = dict(server, allowed_tools=["op0"]) if filtered else server
        catalog = dict(type="mcp_list_tools", id="list", server_label="p", tools=[
            dict(name="op"+str(i), input_schema=schema) for i in range(count)])
        for indirect in (False, True):
            declaration = dict(tool, allowed_callers=["programmatic"]) if indirect else tool
            req = dict(tools=[declaration, local] if sibling else [declaration],
                       input=[catalog, dict(role="user", content="test")],
                       tool_choice="none" if indirect else chosen)
            yield f"capacity/{count}/{sibling}/{indirect}", allowed, req


def cases():
    yield from samples()
    yield from capacity()


if __name__ == "__main__":
    for _, _, obj in cases():
        print(json.dumps(obj, separators=(",", ":")))

"""Additional native planning and SDK cases for review #1130."""
from copy import deepcopy
import json

from cases import messages


def rows():
    fn = dict(type="function", name="lookup", strict=False, parameters=dict(required=["path"]))
    for beta in (False, True):
        suffix = "-beta" if beta else "-ordinary"

        def make(name, tools, *, spent=0, value=None, **options):
            request = dict(input=[dict(role="user", content="read")], tools=tools, **options)
            return dict(name=name + suffix, request=request, value=value or {}, beta=beta,
                        namespace="", spent=spent)

        for key, adapter in (
                ("client", dict(type="tool_search", execution="client")),
                ("server", dict(type="tool_search", execution="server")),
                ("file", dict(type="file_search", vector_store_ids=["vs_docs"])),
                ("program", dict(type="programmatic_tool_calling"))):
            for valid in (False, True):
                yield make(key + ("-ok" if valid else "-same"), [fn, adapter],
                           value={"path": "docs"} if valid else {}, max_tool_calls=1)
            if key in ("server", "program"):
                yield make(key + "-next", [fn, adapter], spent=1, max_tool_calls=1)

        shared = dict(type="integer", enum=list(range(501)))
        obj = dict(type="object")
        union = dict(anyOf=(dict(type="string"),))
        for key, fields in (
                ("shared", dict(properties=dict(left=shared, right=shared))),
                ("annotation", {"$ref":"#/default", "default":obj, "$defs":{"X":obj}}),
                ("open", dict(properties=dict(q=dict(union, additionalProperties=True)))),
                ("required", dict(properties=dict(q=dict(union, required=["x","x"])))),
                ("numeric", dict(properties=dict(q=dict(union, required=[1])))),
                ("valid", dict(properties=dict(q=dict(union, required=["x"], additionalProperties=False)))),
                ("omit", dict(properties=dict(q=dict(type="string")))),
                ("null", dict(properties=dict(q=dict(type="string")), description=None)),
                *((key, {"properties":{"q":{"$ref":"#/$defs/" + path}},
                         "$defs":{"X":union,"00":dict(type="string")}}) for key, path in
                  (("array", "X/anyOf/0"), ("leading", "X/anyOf/00"), ("object", "00")))):
            main = dict(type="function", name="lookup", parameters=dict(type="object", **fields))
            yield make(key + "-own", [main])
            yield make(key + "-peer", [fn, dict(main, name="other")])


def sdk_cases():
    outputs = {}
    for row in rows():
        name = row["name"]
        if not name.startswith("client-"):
            continue
        answer, events = messages(row)
        item = dict(type="tool_search_call", id="s", execution="client", status="completed",
                    call_id="find", arguments={})
        answer["output"].insert(0, item)
        for event in events[2:-1]:
            event["output_index"] = 1
        events[2:2] = [
            dict(type="response.output_item.added", output_index=0, item=dict(item, status="in_progress")),
            dict(type="response.output_item.done", output_index=0, item=deepcopy(item))]
        for i, event in enumerate(events):
            event["sequence_number"] = i
        for mode in ("get", "stream", "numeric", "lookup", "key-json", "key-stream"):
            body = dict(row["request"], model=answer["model"], store=True, stream=mode != "key-json")
            flow = events[:-1] if mode == "lookup" else events[-1:] if mode == "numeric" else events
            wire = "".join("event: " + e["type"] + "\r\ndata: " + json.dumps(e) + "\r\n\r\n" for e in flow)
            outputs[name + "/" + mode] = dict(body=body, beta=row["beta"], mode=mode,
                rid=answer["id"], saved=json.dumps(answer), wire=wire, last=len(events)-1,
                after=len(events)-2 if mode == "numeric" else None, calls=["call_docs"])
    return outputs


def mixed(row):
    answer, _ = messages(row)
    call, = answer["output"]
    client = dict(type="tool_search_call", id="s", execution="client", status="completed",
                  call_id="find", arguments={})
    server = dict(client, execution="server", call_id=None, arguments=dict(paths=["lookup"]))
    result = dict(type="tool_search_output", id="r", execution="server", status="completed",
                  call_id=None, tools=[])
    first = dict(call, id="first", call_id="one", arguments='{"path":"docs"}')
    file = dict(type="file_search_call", id="fs", status="completed", queries=["q"], results=None)
    program = dict(type="program", id="p", call_id="run", code="text(42)", fingerprint="seal")
    end = dict(type="program_output", id="done", call_id="run", result="42", status="completed")
    group = row["name"].split("-")[0]
    answer["output"] = dict(client=[client, call], file=[first, file, call],
        server=[server, result, call] if row["spent"] else [server, call, result],
        program=[program, end, first, call] if row["spent"] else [program, call, end]).get(group, [call])
    return answer, [dict(type="response.completed", response=answer, sequence_number=6)]

"""Fixed local project queries, with ordinary and beta request projections."""
import json
from copy import deepcopy


def requests():
    strict = dict(type="object", properties=dict(path=dict(type="string")), required=["path"],
                  additionalProperties=False)
    extra = dict(strict, additionalProperties=True)
    fn = dict(type="function", name="lookup", strict=False, parameters=extra)
    choice = dict(type="function", name="lookup")
    sibling = dict(type="function", name="other", strict=True, parameters=strict)
    custom = dict(type="custom", name="other")
    search = dict(type="tool_search_call", call_id="s", arguments={})

    def add(*tools):
        return dict(type="additional_tools", role="developer", tools=list(tools))

    def result(*tools, status="completed"):
        return dict(type="tool_search_output", call_id="s", status=status, tools=list(tools))

    def named(*tools):
        return dict(type="namespace", name="project", description="project records", tools=list(tools))

    for key, options in (
            ("auto", {}), ("explicit-auto", dict(parallel_tool_calls=True, tool_choice="auto")),
            ("single", dict(parallel_tool_calls=False)), ("required", dict(tool_choice="required")),
            ("named", dict(tool_choice=choice)),
            ("allow", dict(tool_choice=dict(type="allowed_tools", mode="auto", tools=[choice]))),
            ("allow-required", dict(tool_choice=dict(type="allowed_tools", mode="required", tools=[choice]))),
            ("json", dict(text=dict(format=dict(type="json_object")))),
            ("text", dict(text=dict(format=dict(type="text")))),
            ("schema", dict(text=dict(format=dict(type="json_schema", name="out", schema=strict)))),
            ("strict", dict(tools=[fn, sibling])), ("custom", dict(tools=[fn, custom])),
            ("implicit-empty", dict(tools=[fn, dict(type="function", name="other")])),
            ("implicit-open", dict(tools=[fn, dict(type="function", name="other", parameters=extra)])),
            ("both-open", dict(tools=[fn, dict(sibling, strict=False)])),
            ("deferred", dict(tools=[fn, dict(sibling, defer_loading=True)])),
            ("indirect", dict(tools=[fn, dict(sibling, allowed_callers=["programmatic"])])),
            ("namespaced", dict(tools=[named(fn, sibling)])),
            ("namespaced-choice", dict(tools=[named(fn)], tool_choice=dict(choice, name="project.lookup"))),
            ("add-strict", dict(input=[add(sibling)])),
            ("add-custom", dict(input=[add(custom)])),
            ("replace-strict", dict(tools=[fn, sibling], input=[add(dict(sibling, strict=False))])),
            ("replace-custom", dict(tools=[fn, custom], input=[add(dict(sibling, strict=False))])),
            ("search-strict", dict(input=[search, result(sibling)])),
            ("search-incomplete", dict(input=[search, result(sibling, status="incomplete")])),
            ("search-pending", dict(input=[search, result(sibling, status="in_progress"), result()])),
            ("load", dict(tools=[dict(fn, defer_loading=True)], input=[search, result(fn)],
                          text=dict(format=dict(type="json_object")))),
            ("closed-schema", dict(tools=[dict(fn, parameters=strict)], parallel_tool_calls=False)),
            ("implicit-schema", dict(tools=[fn, dict(type="function", name="other", parameters=strict)])),
            ("ref", dict(tools=[dict(fn, parameters={"$ref": "#/$defs/args", "$defs": {"args": extra}})],
                         tool_choice="required")),
            ("program", dict(tools=[fn, dict(type="programmatic_tool_calling")])),
            ("search-tool", dict(tools=[fn, dict(type="tool_search", execution="client")])),
            ("file", dict(tools=[fn, dict(type="file_search", vector_store_ids=["vs_docs"])])),
            ("web", dict(tools=[fn, dict(type="web_search")])),
            ("add-program", dict(input=[add(dict(type="programmatic_tool_calling"))])),
            ("patch", dict(tools=[fn, dict(type="apply_patch")])),
            ("shell", dict(tools=[fn, dict(type="local_shell")]))):
        req = dict({"tools": [fn]}, **options)
        req["input"] = [*req.get("input", []), dict(role="user", content="Read docs/STATUS.md")]
        yield key, req, "project" if key.startswith("namespaced") else ""


def rows():
    for case, req, namespace in requests():
        for variant, value in (("missing", {}), ("wrong", {"path": 1}),
                               ("ok", {"path": "docs/STATUS.md"}),
                               ("extra", {"path": "docs/STATUS.md", "section": "release"})):
            for beta in (False, True):
                name = case + "-" + variant + ("-beta" if beta else "-ordinary")
                yield dict(name=name, request=deepcopy(req), namespace=namespace, value=value, beta=beta)


def messages(row):
    args = json.dumps(row["value"], ensure_ascii=False, separators=(",", ":"))
    call = dict(type="function_call", id="fc_docs", call_id="call_docs", name="lookup",
                arguments=args, status="completed")
    if row["namespace"]:
        call["namespace"] = row["namespace"]
    start = dict(object="response", id="resp_docs", model="qwen3.8-flash-next", metadata={},
                 background=False, store=True, status="in_progress", output=[])
    answer = dict(start, status="completed", output=[call])
    events = [
        dict(type="response.created", response=start),
        dict(type="response.in_progress", response=start),
        dict(type="response.output_item.added", output_index=0,
             item=dict(call, status="in_progress", arguments="")),
        dict(type="response.function_call_arguments.delta", item_id=call["id"], output_index=0, delta=args),
        dict(type="response.function_call_arguments.done", item_id=call["id"], output_index=0, arguments=args),
        dict(type="response.output_item.done", output_index=0, item=deepcopy(call)),
        dict(type="response.completed", response=answer)]
    return answer, [dict(event, sequence_number=i) for i, event in enumerate(events)]


def sdk_cases():
    def wire(events):
        return "".join("event: " + event["type"] + "\r\ndata: " +
                       json.dumps(event) + "\r\n\r\n" for event in events)

    checks = {}
    for row in rows():
        key, kind, _ = row["name"].rsplit("-", 2)
        if key not in ("required", "single", "json", "strict", "add-custom", "ref",
                        "auto", "replace-strict", "search-strict", "namespaced", "program"):
            continue
        if kind not in ("missing", "ok"):
            continue
        answer, events = messages(row)
        for mode in ("get", "stream", "numeric", "lookup", "key-json", "key-stream"):
            request = dict(row["request"], model=answer["model"], store=True, stream=mode != "key-json")
            cut = len(events) - 1 if mode == "numeric" else 0
            flow = events[:-1] if mode == "lookup" else events[cut:]
            record = dict(body=request, rid=answer["id"], saved=json.dumps(answer), wire=wire(flow),
                          mode=mode, beta=row["beta"], after=cut - 1 if cut else None,
                          last=len(events)-1, calls=["call_docs"])
            checks[row["name"] + "/" + mode] = record
    return checks


def project_cases():
    """Replay an existing Thor dispatch and its answer. Never invoke the tool."""
    import gzip
    from pathlib import Path
    record = Path("docs/evidence/serve-program-choice-20261216/http.json.gz")
    evidence = json.loads(gzip.decompress(record.read_bytes()))
    dispatch = evidence["dispatch"]
    first = json.loads(dispatch["body"])
    call, = [x for x in first["output"] if x["type"] == "function_call"]
    answer = evidence["answer"]
    result, = [x for x in answer["request"]["input"] if x["type"] == "function_call_output"]
    assert result["call_id"] == call["call_id"]
    assert call["name"] == "read_release" and result["output"] == '{"revision": 792}'
    saved = evidence["saved"]["body"]
    resource = json.loads(saved)
    frames = [p for p in answer["body"].split("\r\n\r\n") if p.strip()]
    assert len(frames) == 18 and json.loads(frames[-1].split("data: ")[1])["response"] == resource
    cases = {}
    for beta in (False, True):
        suffix = "beta" if beta else "ordinary"
        cases["dispatch-" + suffix] = dict(mode="get", wire="", saved=dispatch["body"], beta=beta,
            rid=first["id"], after=None, body=dispatch["request"], calls=[call["call_id"]], result=result)
        for mode in ("get", "stream", "numeric"):
            tail = frames[-1] + "\r\n\r\n" if mode == "numeric" else answer["body"]
            cases["answer-" + mode + "-" + suffix] = dict(mode=mode, wire=tail, saved=saved, beta=beta,
                rid=resource["id"], body=answer["request"], calls=[], after=16 if mode == "numeric" else None,
                answer=result["output"])
    return cases

"""Observe order only where the stream or an expanded prompt proves it."""
from copy import deepcopy
import json
from cases import messages


def rows():
    fn = dict(type="function", name="lookup", strict=False, parameters=dict(required=["path"]))
    user = dict(role="user", content="read")
    named = dict(type="function", name="lookup")
    for beta in (False, True):
        for ok in (False, True):
            def make(tag, request, spent=0):
                name = tag + ("-ok" if ok else "-missing") + ("-beta" if beta else "-ordinary")
                return dict(name=name, request=request, spent=spent, namespace="", beta=beta,
                            value={"path":"docs"} if ok else {})
            for phase in ("same", "next"):
                spent = int(phase == "next")
                file = dict(type="file_search", vector_store_ids=["vs_docs"])
                yield make("file-"+phase, dict(input=[user], tools=[fn, file], max_tool_calls=1), spent)
                mcp = dict(type="mcp", server_label="docs", server_url="https://q4t.invalid/mcp",
                           require_approval="never")
                listed = dict(type="mcp_list_tools", id="mcp_list_docs", server_label="docs",
                              tools=[dict(name="list", input_schema=dict(type="object"))])
                yield make("mcp-"+phase, dict(input=[listed, user], tools=[fn, mcp], tool_choice="required",
                                             max_tool_calls=1), spent)
            add = dict(type="additional_tools", role="developer", tools=[fn])
            for key, opt in (
                    ("parallel", dict(parallel_tool_calls=False)),
                    ("required", dict(tool_choice="required")),
                    ("named", dict(tool_choice=named)),
                    ("allowed", dict(tool_choice=dict(type="allowed_tools", mode="auto", tools=[named]))),
                    ("json", dict(text=dict(format=dict(type="json_object")))),
                    ("schema", dict(text=dict(format=dict(type="json_schema", name="result", schema=dict(
                        type="object", properties={}, required=[], additionalProperties=False))))),
                    ("auto", dict(tool_choice="auto")),
                    ("text", dict(text=dict(format=dict(type="text"))))):
                yield make("prompt-"+key, dict(input=[add,user], **opt))


def setup(row):
    answer, events = messages(row)
    name = row["name"]
    request = deepcopy(row["request"])
    if name.startswith("prompt"):
        request = dict(input=request["input"], prompt=dict(id="pmpt_a", version="1"))
        for event in events:
            if "response" in event:
                event["response"].update(prompt=request["prompt"], **{
                    k:v for k,v in row["request"].items() if k != "input"})
        return request, answer, events, 2

    def frame(tag, **values):
        return dict(type="response." + tag, output_index=0, **values)

    if name.startswith("file"):
        item = dict(type="file_search_call", id="fs_a", status="completed", queries=["q"], results=None)
        start = dict(item, queries=[], status="in_progress")
        prefix = [frame("file_search_call.in_progress", item_id="fs_a")]
        end = [frame("file_search_call." + phase, item_id="fs_a") for phase in ("searching", "completed")]
    else:
        item = dict(type="mcp_call", id="m", status="completed", server_label="docs",
                    name="list", arguments="{}", output="project record")
        start = dict(item, status="in_progress", arguments="", output=None)
        prefix = [frame("mcp_call.in_progress", item_id="m"),
                  frame("mcp_call_arguments.delta", item_id="m", delta="{}")]
        end = [frame("mcp_call_arguments.done", item_id="m", arguments="{}"),
               frame("mcp_call.completed", item_id="m")]
    prefix.insert(0, frame("output_item.added", item=start))
    end.append(frame("output_item.done", item=item))
    answer["output"].insert(0, item)
    for event in events[2:-1]:
        event["output_index"] = 1
    if row["spent"]:
        events[2:2] = prefix + end
        first = len(prefix) + len(end) + 2
    else:
        events[4:4] = end
        events[2:2] = prefix
        first = len(prefix) + 2
    return request, answer, [dict(e, sequence_number=i) for i, e in enumerate(events)], first


def sdk_cases():
    result = {}
    for row in rows():
        request, answer, events, first = setup(row)
        for mode in (("get", "stream", "numeric", "lookup") if row["name"].startswith("prompt")
                     else ("stream", "numeric", "lookup")):
            body = dict(request, model=answer["model"], store=True, stream=True)
            # Numeric restarts on the first argument fragment. Clean EOF
            # after it queries the original ID and retains the pending item.
            after = first if mode == "numeric" else None
            flow = events[first+1:] if mode == "numeric" else events[:first+2] if mode == "lookup" else events
            wire = "".join("event: " + e["type"] + "\r\ndata: " + json.dumps(e) + "\r\n\r\n" for e in flow)
            result[row["name"] + "/" + mode] = dict(body=body, beta=row["beta"], mode=mode,
                rid=answer["id"], saved=json.dumps(answer), wire=wire, last=len(events)-1,
                after=after, calls=["call_docs"])
    return result


def cuts():
    """Resume after every numbered event preceding the terminal."""
    result = {}
    for row in rows():
        if row["name"].startswith("prompt"):
            continue
        request, answer, events, first = setup(row)
        body = dict(request, model=answer["model"], store=True, stream=True)
        end = next(e["sequence_number"] for e in events
                   if e["type"] == "response.output_item.done" and e["output_index"] == 0)
        for after in range(len(events)-1):
            for mode in ("numeric", "lookup"):
                flow = events[after+1:] if mode == "numeric" else events[after+1:-1]
                wire = "".join("event: " + e["type"] + "\r\ndata: " + json.dumps(e) + "\r\n\r\n" for e in flow)
                result[row["name"] + "/" + str(after) + "/" + mode] = dict(body=body, beta=row["beta"],
                    mode=mode, rid=answer["id"], saved=json.dumps(answer), wire=wire, last=len(events)-1,
                    after=after, calls=["call_docs"], first=first, hosted_done=end)
    return result

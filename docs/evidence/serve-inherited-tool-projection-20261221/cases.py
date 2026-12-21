"""Local inputs, trusted histories, and direct native catalog observations."""
from copy import deepcopy
from itertools import product
import json
from pathlib import Path


def declarations():
    fields = dict(z=dict(type="integer"), path=dict(type="string"))
    basic = dict(type="object", properties=fields)
    strict = dict(basic, required=list(fields), additionalProperties=False)
    for key, opts in (
        ("empty", {}), ("null", dict(strict=None, parameters=None)),
        ("optional", dict(parameters=basic)), ("null-flag", dict(parameters=basic, strict=None)),
        ("closed", dict(parameters=strict)), ("explicit", dict(parameters=strict, strict=True)),
        ("advisory", dict(parameters=basic, strict=False)),
        ("open", dict(parameters=dict(basic, additionalProperties=True))),
        ("ref", dict(parameters={"$ref":"#/$defs/args","$defs":{"args":basic}})),
        ("incomplete", dict(parameters=dict(type="object", properties=dict(q=dict(type="array"))))),
        ("nested-open", dict(parameters=dict(type="object", properties=dict(child=dict(type="object",additionalProperties=True))))),
        ("shared", dict(parameters=dict(type="object", properties=dict(n=dict(type="array",items=basic))))),
    ):
        yield key, dict(type="function", name="lookup", output_schema=dict(type="string"), **opts)


def rows():
    replacement = dict(type="function", name="lookup", parameters=dict(
        type="object", properties=dict(row=dict(type="integer"))), output_schema=dict(type="integer"))
    user = dict(role="user", content="Read docs/STATUS.md")
    for (tag, submitted), mode, beta in product(declarations(), (
            "plain", "previous", "conversation", "namespace", "search", "deferred", "group"), (False, True)):
        def group(tool):
            if mode in ("namespace", "group"):
                return dict(type="namespace", name="project", description="Project", tools=[tool])
            return tool
        extra = {}
        history = []
        tool = deepcopy(submitted)
        if mode in ("deferred", "group"):
            tool["defer_loading"] = True
            extra["lookup"] = dict(paths=["project.lookup" if mode == "group" else "lookup"])
        tools = [group(tool)]
        if "lookup" in extra:
            tools.append(dict(type="tool_search", execution="server"))
        req = dict(input=[user], tools=tools, model="qwen3.8-flash-next")
        if mode in ("previous", "conversation", "namespace", "search"):
            if mode == "conversation":
                req["conversation"] = "conv_docs"
            else:
                req["previous_response_id"] = "resp_earlier"
            if mode == "search":
                history = [dict(type="tool_search_call", call_id="s", arguments={}),
                           dict(type="tool_search_output", call_id="s", status="completed", tools=[replacement])]
            else:
                history = [dict(type="additional_tools", role="developer", tools=[group(replacement)])]
        name = tag + ":" + mode + (":beta" if beta else ":ordinary")
        yield dict(name=name, beta=beta, request=req, resolved=[*history,user], **extra)

def child(items):
    return items[0]["tools"][0] if items[0]["type"] == "namespace" else items[0]


def arguments(key):
    if key in ("empty", "null", "incomplete"):
        return {}
    if key == "nested-open":
        return {"child":{}}
    obj = {"z":1, "path":"docs/STATUS.md"}
    return {"n":[obj]} if key == "shared" else obj


def setup(row, native):
    catalog = native[row["name"]]["output"]
    assert catalog["name"] == row["name"]
    tag, group, _ = row["name"].split(":")
    req = deepcopy(row["request"])
    history = row["resolved"][:-1]
    local = {}
    if history:
        reference = "conversation" if group == "conversation" else "previous_response_id"
        local = dict(inherited={reference:req[reference], "items":history})
    data = {"row":7} if history else arguments(tag)
    lookup = dict(type="function_call", id="fc_a", call_id="call_a", name="lookup",
                  status="completed", arguments=json.dumps(data,separators=(",",":")))
    if group in ("namespace", "group"):
        lookup["namespace"] = "project"
    result = "794" if history else '"docs/STATUS.md"'
    response = dict(object="response", id="resp_docs", model=req["model"], store=True, metadata={},
        usage=dict(input_tokens=10, input_tokens_details=dict(cached_tokens=0,cache_write_tokens=0),
                   output_tokens=8, output_tokens_details=dict(reasoning_tokens=0),total_tokens=18),
        background=False, status="completed", created_at=100, completed_at=101, error=None, incomplete_details=None,
        previous_response_id=req.get("previous_response_id"), tool_choice="auto", parallel_tool_calls=True,
        max_tool_calls=None, prompt=None, tools=deepcopy(catalog["initial"]), output=[lookup])
    if group == "conversation":
        response["conversation"] = dict(id=req["conversation"])
    if catalog["discovered"]:
        response["output"][:0] = [
            dict(type="tool_search_call", id="ts_a", call_id=None, execution="server", status="completed",
                 arguments=row["lookup"]),
            dict(type="tool_search_output", id="tso_a", call_id=None, execution="server",
                 status="completed", tools=deepcopy(catalog["discovered"]))]
    return dict(request=req, history=local or None, answer=response, result=result)


def events(answer):
    start = dict(answer, output=[], status="in_progress", completed_at=None, usage=None)
    sequence = [dict(type="response.created", response=start),
                dict(type="response.in_progress", response=start)]
    for i, item in enumerate(answer["output"]):
        first = deepcopy(item)
        if item["type"] == "function_call":
            first.update(status="in_progress", arguments="")
        elif item["type"] == "tool_search_call":
            first.update(status="in_progress", arguments={})
        sequence.append(dict(type="response.output_item.added", output_index=i, item=first))
        if item["type"] == "function_call":
            args = dict(item_id=item["id"], output_index=i)
            sequence.append(dict(type="response.function_call_arguments.delta", delta=item["arguments"], **args))
            sequence.append(dict(type="response.function_call_arguments.done", arguments=item["arguments"], **args))
        sequence.append(dict(type="response.output_item.done", output_index=i, item=deepcopy(item)))
    sequence.append(dict(type="response.completed", response=answer))
    return [dict(e, sequence_number=i) for i,e in enumerate(sequence)]

def changes(row, native):
    req = row["request"]
    good = setup(row, native)
    key, mode, _ = row["name"].split(":")
    yield "original", True, good
    if good["history"]:
        altered = deepcopy(good)
        altered["answer"]["output"][-1]["name"] = "unlisted"
        yield "unknown", False, altered
    if row.get("lookup"):
        # A certified empty prefix adds no declarations. Only the observed
        # search can activate this tool, including inside a namespace.
        restored = deepcopy(good)
        if mode == "group":
            restored["request"]["conversation"] = "conv_docs"
            restored["answer"]["conversation"] = dict(id="conv_docs")
            prefix = dict(conversation="conv_docs", items=[])
        else:
            restored["request"]["previous_response_id"] = restored["answer"]["previous_response_id"] = "resp_old"
            prefix = dict(previous_response_id="resp_old", items=[])
        restored["history"] = dict(inherited=prefix)
        yield "activated", True, restored
        altered = deepcopy(restored)
        del altered["answer"]["output"][:-1]
        altered["answer"]["output"][0]["arguments"] = "{}"
        yield "inactive", False, altered
    wrong = deepcopy(good)
    wrong["result"] = '"docs/STATUS.md"' if good["history"] else "794"
    yield "wrong-result", False, wrong
    if good["history"]:
        altered = deepcopy(good)
        altered["answer"]["tools"] = deepcopy(native[row["name"]]["output"]["active"])
        yield "active-instead", False, altered
        altered = deepcopy(good)
        altered["answer"]["output"][-1]["arguments"] = json.dumps(arguments(key))
        yield "stale-arguments", False, altered
    for target in (("initial", "discovered") if row.get("lookup") else ("initial",)):
        def copy():
            altered = deepcopy(good)
            response = altered["answer"]
            tools = response["tools"] if target == "initial" else response["output"][1]["tools"]
            return altered, child(tools)

        altered, tool = copy()
        tool["description"] = "another function"
        yield target + "-description", False, altered

        altered, tool = copy()
        tool.pop("strict")
        yield target + "-omission", False, altered

        altered, tool = copy()
        original = child(req["tools"])
        if tool["strict"]:
            tool.update(strict=False, parameters=original.get("parameters") or
                        dict(type="object", properties={}, additionalProperties=False))
        else:
            tool["strict"] = True
            params = tool["parameters"]
            params.update(required=list(params.get("properties", {})),additionalProperties=False)
        yield target + "-flipped", False, altered

        altered, tool = copy()
        if key in ("optional","null-flag","closed","explicit","ref","shared"):
            schema = tool["parameters"]
            if key == "ref":
                schema = schema["$defs"]["args"]
            if key == "shared":
                schema = schema["properties"]["n"]["items"]
            schema["required"].reverse()
            yield target + "-reordered", key != "explicit", altered


def fixtures(native):
    for row in rows():
        for tag, valid, case in changes(row, native):
            yield dict(case, name=row["name"] + "/" + tag, beta=row["beta"], valid=valid)

def sdk_cases(native):
    for case in fixtures(native):
        base, tag = case["name"].split("/")
        key, mode, _ = base.split(":")
        if (key, mode) not in (("closed","previous"), ("null-flag","conversation"), ("ref","namespace"),
                               ("incomplete","search"), ("optional","deferred"), ("closed","deferred"), ("shared","group")):
            continue
        if tag not in ("unknown","inactive","activated","original","initial-flipped","discovered-flipped","discovered-reordered",
                       "discovered-description","stale-arguments","wrong-result","active-instead",
                       "initial-omission","discovered-omission"):
            continue
        if mode in ("group","deferred") and tag == "initial-flipped":
            continue
        answer = case["answer"]
        frames = events(answer)
        for direction in ("get","stream","numeric","lookup"):
            after = len(frames)-2 if direction == "numeric" else None
            if direction == "numeric":
                flow = frames[-1:]
            elif direction == "lookup":
                flow = frames[:-1]
            else:
                flow = frames
            wire = "".join("event: " + e["type"] + "\r\ndata: " + json.dumps(e) + "\r\n\r\n" for e in flow)
            yield case["name"]+"/"+direction, dict(body=dict(case["request"],store=True,stream=True),
                mode=direction, beta=case["beta"], after=after, history=case["history"], valid=case["valid"],
                result=case["result"], rid=answer["id"], wire=wire, saved=json.dumps(answer), last=len(frames)-1)

"""Use retained native responses to exercise the original request's call limits."""
from copy import deepcopy
import json
from pathlib import Path
import sys
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "serve-response-tool-policy-20261214"))
import replay as policy
from replay import matrix as policy_matrix


def matrix():
    native = policy.cases.originals()
    tls = policy_matrix()
    native["answer"] = tls["tls-nullable"]
    native["call"] = tls["tls-call"]
    refusal = HERE.parent / "serve-refusal-business-20261112/response-refusal.wire"
    events = [json.loads(s[6:]) for s in refusal.read_text().splitlines() if s.startswith("data: {")]
    native["refusal"] = dict(events=events, resource=events[-1]["response"], start=None, lookup=False)
    mod = policy.cases.MOD
    posted = json.loads((mod / "prewarm.request.json").read_bytes())["request"]
    native["warm"] = dict(events=[], resource=json.loads((mod / "prewarm.wire").read_bytes()),
                          start=None, lookup=False)
    rows = {}
    function = dict(type="function", name="project.read_project_record")
    custom = dict(type="custom", name="project.raw")
    allowed = dict(type="allowed_tools", mode="required", tools=[function, custom])
    tools = [native["namespace-" + k]["request"]["tools"][0] for k in ("function", "custom")]
    # Keep namespaces separate in the original requests and combine for subset selection.
    tools = [dict(tools[0], tools=[t["tools"][0] for t in tools])]

    def add(name, source, valid=True, **options):
        row = deepcopy(native[source])
        row.pop("wire", None)
        row.update(valid=valid, request=options or row.get("request"))
        rows[name] = row
        return row

    def paths(name, source, valid, **options):
        for mode in ("stream", "json", "suffix", "lookup"):
            row = add(name + "-" + mode, source, valid, **dict(options, stream=True))
            if mode == "json":
                row["events"] = []
            elif mode == "suffix":
                row["start"] = row["events"][-2]["sequence_number"]
                row["events"] = row["events"][-1:]
            elif mode == "lookup":
                row["lookup"] = True
                row["events"] = row["events"][:5]

    both = native["mixed"]["request"]["tools"]
    for value in (False, True, None):
        paths("parallel-" + str(value), "mixed", value is not False, tools=both,
              tool_choice="required", parallel_tool_calls=value)
    add("limit-only", "mixed", False, parallel_tool_calls=False)
    add("inherited", "mixed", False, previous_response_id="resp_old", parallel_tool_calls=False)
    add("subset-multi", "mixed", tools=both, tool_choice=dict(allowed, tools=both))
    add("host-budget", "mixed", tools=both, max_tool_calls=1)
    for kind, selector in (("function", function), ("custom", custom)):
        source = "namespace-" + kind
        add("single-" + kind, source, tools=tools, tool_choice=selector, parallel_tool_calls=False)
        add("async-" + kind, "async-" + kind, **native["async-" + kind]["request"],
            tool_choice="required", parallel_tool_calls=False)
        add("child-" + kind, "program-" + kind, **native["program-" + kind]["request"],
            tool_choice="required", parallel_tool_calls=False)
        for named in (False, True):
            # Inject a second independently identified instance of the same public tool.
            row = add(("named-" if named else "allowed-") + kind, source, not named, tools=tools,
                      tool_choice=selector if named else dict(allowed, tools=[selector]),
                      parallel_tool_calls=True)
            row["events"] = []
            output = row["resource"]["output"]
            output.append(dict(output[0], id=output[0]["id"] + "_2", call_id="call_second"))
        add("missing-" + kind, "answer", False, tools=tools, tool_choice=selector)
    add("native-tls", "call")
    add("native-answer", "answer")
    paths("missing-required", "answer", False, tools=tools, tool_choice="required")
    paths("missing-subset", "answer", False, tools=tools, tool_choice=allowed)
    paths("optional", "answer", True, tools=tools, tool_choice=dict(allowed, mode="auto"))
    add("named-inherited", "answer", False, previous_response_id="resp_old", tool_choice=function)
    add("only-direct-subset", "answer", False, tools=[*tools, dict(type="file_search")],
        tool_choice=allowed)
    add("dynamic", "answer", previous_response_id="resp_old", tools=tools, tool_choice="required")
    add("open-choice", "answer", tools=[*tools, dict(type="web_search")], tool_choice="required")
    add("truncated", "truncated", tools=tools, tool_choice=custom)
    paths("refusal", "refusal", True, tools=tools, tool_choice=function)
    add("warm", "warm", tools=tools, tool_choice="required", moderation=posted["moderation"],
        prompt_cache_options=posted["prompt_cache_options"])
    add("warm-call", "namespace-function", False, tools=tools, prompt_cache_options={"prewarm": True})
    for field, value in (("error", dict(code="server_error", message="failed")),
                         ("incomplete_details", dict(reason="max_output_tokens"))):
        paths(field, "namespace-function", False, tools=tools, tool_choice=function)
        for mode in ("stream", "json", "suffix", "lookup"):
            rows[field + "-" + mode]["resource"][field] = value
    for name, tag in (("wrong-object", "conversation"), ("null-object", None)):
        row = add(name, "namespace-function", False, tools=tools, tool_choice=function)
        row["resource"]["object"] = tag
    return rows


def read(directory, mode):
    with patch.object(policy, "matrix", matrix):
        return policy.read(directory, mode)


def transport():
    with patch.object(policy, "matrix", matrix):
        return policy.transport()


if __name__ == "__main__":
    if sys.argv[1] == "sdk":
        result = policy.sdk.run(json.loads(Path(sys.argv[2]).read_bytes()), transport())
    else:
        result = read(Path(sys.argv[2]), sys.argv[1])
    print(json.dumps(result, indent=2))

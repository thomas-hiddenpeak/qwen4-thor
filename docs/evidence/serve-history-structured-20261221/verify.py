"""Six SDKs reading structured history and opaque application data."""
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import gzip
import json
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
SELECTORS = HERE.parent / "serve-history-selectors-20261221"
FOLDERS = {
    "inputs": "serve-input-item-recovery-20261220",
    "conversation": "serve-conversation-pages-20261220",
    "single": "serve-conversation-item-read-20261221",
}
TAGS = ["python-" + v for v in ("2.8.1", "2.33.0", "3.42.1", "3.55.1")] + ["node-6.34.0", "node-7.47.0"]
OPTIONS = ["computer_call_output.output.image_url"]


def variants(inputs, agents):
    def pair(label, item, **changes):
        yield label, item, True
        for name, value in changes.items():
            yield label + "-" + name, dict(item, **{name: value}), False

    finished = dict(status="completed", call_id="call")
    direct = dict(type="direct")
    program = dict(type="program", caller_id="p")
    missing = dict(type="program")
    check = dict(id="notice", message=None, code="note")
    click = dict(type="click", x=-1, y=2, button="left", keys=None)
    actions = [click, dict(type="double_click", x=0, y=0, keys=[]),
               dict(type="drag", path=[dict(x=1, y=2)]), dict(type="keypress", keys=["a"]),
               dict(type="move", x=3, y=4), dict(type="screenshot"),
               dict(type="scroll", x=0, y=0, scroll_x=0, scroll_y=1),
               dict(type="type", text="x"), dict(type="wait")]
    computer = dict(type="computer_call", pending_safety_checks=[check], **finished)
    yield from pair("computer-one", dict(computer, action=click),
                    action=dict(click, button="near"), pending_safety_checks=[check, dict(message=None)])
    yield from pair("computer-many", dict(computer, actions=actions),
                    actions=actions+[dict(type="drag", path=[dict(x=True, y=1)])])
    for i, action in enumerate([dict(type="double_click", x=0, y=0), dict(type="wait", key="1"),
                                dict(type="keypress", keys=[1]), dict(type="screenshot", extra=1)]):
        yield "action-%d" % i, dict(computer, action=action), False
    screen = dict(type="computer_screenshot", image_url="data:x", file_id="file_x")
    result = dict(type="computer_call_output", output=screen, acknowledged_safety_checks=[check], **finished)
    yield from pair("screenshot", result, output=dict(screen, file_id=0),
                    acknowledged_safety_checks=[check, dict(id="other", message=False)])
    yield "screenshot-extra", dict(result, output=dict(screen, detail=None)), False
    yield "redacted", dict(result, output=dict(type="computer_screenshot")), True
    reason = dict(type="reasoning", summary=[dict(type="summary_text", text="s")],
                  content=[dict(type="reasoning_text", text="r")])
    yield from pair("reason", reason, summary=reason["content"], content=[dict(type="reasoning_text")])
    yield "reason-empty", dict(type="reasoning", summary=[]), True
    custom = dict(type="custom_tool_call", name="q", caller=direct, input="opaque", call_id="call")
    if inputs:
        custom["status"] = "completed"
    yield from pair("custom", custom, caller=dict(direct, caller_id="x"))
    function = dict(type="function_call", name="q", caller=program, arguments="{opaque", **finished)
    yield from pair("function", function, caller=missing)
    yield "caller-null", dict(function, caller=None), True
    for name in ("custom", "function"):
        result = dict(type=name+"_tool_call_output" if name == "custom" else "function_call_output",
                      call_id="call", output="{opaque", caller=program)
        if inputs or name == "function":
            result["status"] = "completed"
        yield from pair(name+"-output", result, caller=missing)
    operation = dict(type="update_file", path="a", diff="x")
    patch = dict(type="apply_patch_call", operation=operation, caller=program, **finished)
    yield from pair("patch", patch, caller=missing, operation=dict(type="create_file", path="a"))
    yield "delete-extra", dict(patch, operation=dict(operation, type="delete_file")), False
    yield from pair("patch-result", dict(type="apply_patch_call_output", caller=direct, **finished),
                    caller=dict(type="indirect"))
    action = dict(commands=["echo"], max_output_length=None, timeout_ms=None)
    env = dict(type="container_reference", container_id="c")
    shell = dict(type="shell_call", action=action, caller=program, environment=env, **finished)
    yield from pair("shell", shell, action=dict(action, commands=["x", False]), caller=missing,
                    environment=dict(type="container_reference"))
    yield "local", dict(shell, environment=dict(type="local")), True
    exit_row = dict(outcome=dict(type="exit", exit_code=-1), stderr="", stdout="x")
    timeout = dict(exit_row, outcome=dict(type="timeout"))
    out = dict(type="shell_call_output", output=[timeout, exit_row], caller=None,
               max_output_length=None, **finished)
    yield from pair("shell-result", out, caller=missing,
                    output=[timeout, dict(exit_row, outcome=dict(type="exit"))])
    local = dict(type="exec", command=["echo"], env={"type":"1", "__proto__":"2"}, user=None)
    yield from pair("local-shell", dict(type="local_shell_call", action=local, **finished),
                    action=dict(local, env={"type": False}))
    error = dict(code=None, param=None, type="invalid", message="x",
                 moderation_details=dict(categories=["x"], moderation_stage="output"))
    image = dict(type="image_generation_call", status="failed", result=None, error=error)
    yield from pair("image", image, error=dict(error, moderation_details=dict(categories=[])))
    opaque = {"type":[1, None], "max_results":"opaque", "strict":0, "nested":{"$ref": "unused"}}
    fmt = dict(type="json_schema", schema=opaque, name="q", strict=None)
    config = dict(type="configuration_update", reasoning=dict(effort=None), text=dict(format=fmt))
    yield from pair("configuration", config, reasoning=dict(effort="bad"),
                    text=dict(format=dict(fmt, schema=[])))
    yield "format-bool", dict(config, text=dict(format=dict(fmt, strict=1))), False
    yield "default-configuration", dict(type="configuration_update"), True
    declared = dict(name="q", input_schema=opaque, annotations=[None])
    listing = dict(type="mcp_list_tools", tools=[declared], server_label="server")
    yield from pair("listing", listing, tools=[declared, dict(name="q")])
    mcp = dict(type="mcp_call", arguments="{}", name="q", server_label="server")
    for label, item in [("protocol", dict(type="mcp_protocol_error", code=-1, message="m")),
                        ("http", dict(type="http_error", code=403, message="m")),
                        ("execution", dict(type="mcp_tool_execution_error", content=opaque))]:
        yield from pair(label, dict(mcp, error=item), error=dict(type=item["type"]))
    yield "error-null", dict(mcp, error=None), True
    if inputs:
        yield "error-string", dict(mcp, error="failed"), True
    search = dict(type="tool_search_call", arguments=opaque, execution="client", **finished)
    yield "opaque-arguments", search, True
    yield "opaque-scalar", dict(search, arguments=False), True

    fn = dict(type="function", name="q", parameters=opaque, strict=True, defer_loading=False)
    mcp_tool = dict(type="mcp", server_label="s", headers={"type":"s", "__proto__":"t"})
    images = dict(type="web_search", search_content_types=["image", "text"],
                  image_settings=dict(max_results=128, caption=False), external_web_access=True,
                  user_location=dict(city="市", country="CN"))
    namespace = dict(type="namespace", name="q", description="d",
                     tools=[dict(type="function", name="f", parameters=1)])
    tool_rows = [fn, mcp_tool, images, namespace, dict(type="computer"), dict(type="local_shell"),
                 dict(type="programmatic_tool_calling"), dict(type="code_interpreter", container="c"),
                 dict(type="shell", environment=dict(type="container_auto")), dict(type="apply_patch"),
                 dict(type="custom", name="f"), dict(type="file_search", vector_store_ids=[]),
                 dict(type="computer_use_preview", display_width=1, display_height=1, environment="linux"),
                 dict(type="web_search_preview"), dict(type="tool_search", parameters=[0]),
                 dict(type="image_generation")]
    tools = dict(type="additional_tools", role="assistant", tools=tool_rows)
    yield from pair("additional", tools, tools=[fn, dict(namespace, tools=[dict(type="message")])])
    yield from pair("discovered", dict(type="tool_search_output", tools=tool_rows, execution="client", **finished),
                    tools=[dict(type="function", name="f")])
    yield "domains-bound", dict(tools, tools=[dict(images, filters=dict(allowed_domains=["x"]*100))]), True
    yield "no-settings", dict(tools, tools=[dict(type="web_search", search_content_types=["text"])]), True
    for label, tool in [
        ("enum-bool", dict(fn, defer_loading=0)), ("map", dict(mcp_tool, headers={"type":False})),
        ("country", dict(images, user_location=dict(country="CN\n"))),
        ("region-lf", dict(images, user_location=dict(region="east\n"))),
        ("domain-lf", dict(images, filters=dict(allowed_domains=["example.org\n"]))),
        ("city", dict(images, user_location=dict(city="市"*86))),
        ("integer", dict(images, image_settings=dict(max_results=129))),
        ("flag", dict(images, image_settings=dict(caption=1))),
        ("conditional", dict(images, search_content_types=["text"])),
        ("required", dict(type="web_search", image_settings={})),
        ("empty", dict(type="web_search", search_content_types=[])),
        ("unique", dict(images, search_content_types=["image", "image"])),
        ("domains", dict(images, filters=dict(allowed_domains=["x"]*101))),
        ("domain", dict(images, filters=dict(blocked_domains=["x/y"]))),
        ("unknown", dict(images, extra=None))]:
        yield "tool-" + label, dict(tools, tools=[fn, tool]), False
    if agents:
        agent = dict(agent_name="helper")
        base = dict(action="list_agents", call_id="call", agent=agent)
        yield from pair("agent-call", dict(type="multi_agent_call", arguments="{}", **base),
                        agent=dict(agent_name=1))
        yield from pair("agent-result", dict(type="multi_agent_call_output", output=[], **base),
                        agent=dict(agent, id="extra"))
        yield from pair("agent-message", dict(type="message", role="assistant", status="completed",
                                              agent=agent, content=[]), agent={})
        yield "agent-null", dict(type="multi_agent_call", arguments="{}", **dict(base, agent=None)), True


def cases(group):
    inputs, single = group == "inputs", group == "single"
    pages = json.loads(gzip.decompress((SELECTORS / "native.json.gz").read_bytes()))[
        "inputs" if inputs else "conversation"]
    rows = []
    for beta in ([False, True] if inputs else [False]):
        def add(name, items, mask, ok=True, first=False, multi=False):
            include = [key for i, key in enumerate(OPTIONS) if (1 << i) & mask]
            value = items[-1] if single else dict(object="list", data=items, first_id=items[0]["id"],
                                                 last_id=items[-1]["id"], has_more=first)
            rows.append(dict(id="resp_fields" if inputs else "conv_fields", item=items[-1]["id"],
                             name=("beta/" if beta else "") + name, include=include, code=200,
                             raw=json.dumps(value), ok=ok, beta=beta, multi=multi, save=first,
                             start=first, after=not first and not single,
                             query=dict(limit=10, order="asc", include=include)))
        if not single:
            add("cursor", [dict(type="file_search_call", queries=["q"], status="completed", id="cursor")], 0, first=True)
        prefix = dict(type="compaction", id="prior", encrypted_content="retained")
        for multi in ([False, True] if beta else [False]):
            for name, item, valid in variants(inputs, multi):
                add(("multi/" if multi else "") + name, [prefix, dict(item, id="current")],
                    1, ok=valid, multi=multi)
        add("continue", [pages[0]["data"][0]], 0)
    return rows


def collect(paths, source):
    sdk = json.loads(paths.read_bytes())
    payload = {k:json.dumps(cases(k)).encode() for k in FOLDERS}

    def probe(group, tag):
        folder = HERE.parent / FOLDERS[group]
        command = ([sdk[tag], "-IB", folder / "probe.py", source] if tag.startswith("python-")
                   else ["node", folder / "probe.mjs", source, sdk[tag]])
        return json.loads(subprocess.check_output(command, input=payload[group], timeout=60))

    with ThreadPoolExecutor(max_workers=3) as pool:
        jobs = {(g, t):pool.submit(probe, g, t) for g in FOLDERS for t in TAGS}
        return {g:{t:jobs[g,t].result() for t in TAGS} for g in FOLDERS}


def check(data, before):
    totals = Counter()
    assert data.keys() == FOLDERS.keys()
    for group, runs in data.items():
        assert runs.keys() == set(TAGS)
        rows = cases(group)
        for tag, obs in runs.items():
            modes = ["node"] if tag.startswith("node-") else ["sync", "async_"]
            auth = ["key"] if tag == "python-2.8.1" else ["key", "workload"]
            assert obs["version"] == tag.split("-")[1] and set(obs) == {"version", *modes}
            for mode in modes:
                assert len(obs[mode]) == len(rows) * len(auth)
                for row in rows:
                    path = "/gateway/v1/" + ("responses/" + row["id"] + "/input_items" if group == "inputs"
                                              else "conversations/" + row["id"] + "/items")
                    query = [["include[]", v] for v in row["include"]]
                    if group == "single":
                        path += "/" + row["item"]
                    else:
                        query += [["order","asc"], ["limit","10"]]
                    if row["after"]:
                        query.append(["after","cursor"])
                    if row["beta"]:
                        query.append(["beta","true"])
                    header = "responses_multi_agent=v1" if row["multi"] else None
                    expected = dict(trace=[["GET",path,sorted(query),"0",header]],
                                    outcome=json.loads(row["raw"]) if row["ok"] or before else "reject")
                    for identity in auth:
                        label = identity + "/" + row["name"]
                        got = obs[mode][label]
                        assert got == expected, (group, tag, mode, label, got, expected)
                        totals["valid" if row["ok"] else "missed" if before else "rejected"] += 1
    print("before" if before else "after", dict(totals))
    return totals


def contract_table():
    table = []
    for group in FOLDERS:
        for row in cases(group):
            kind = {"inputs": "agent_history_input_items_list" if row["multi"] else "input_items_list",
                    "conversation": "conversation_items", "single": "conversation_item"}[group]
            table.append((row["name"], kind, json.loads(row["raw"]), row["ok"]))
    return table


def contracts():
    import runpy
    sys.path.insert(0, str(ROOT))
    compare = runpy.run_path(str(HERE.parent / "serve-history-function-contract-20261221/verify.py"))["compare"]
    table = contract_table()
    result = compare(ROOT / "docs", table)
    for key in ("project", "standard", "bundle"):
        # Only the project validator understands x-q4t-max-utf8-bytes.
        # All readers must still reject the 258-byte city on every route.
        for row, accepted in zip(table, result[key], strict=True):
            extension = key != "project" and row[0].endswith("tool-city")
            assert accepted == (row[3] or extension), (key, row[:2], accepted)
    print(len(table), "pages and items per contract", sum(row[3] for row in table), "valid")
    return result["files"]


def verify():
    import argparse
    import hashlib
    parser = argparse.ArgumentParser()
    parser.add_argument("--sdk", type=Path)
    parser.add_argument("--before", type=Path)
    parser.add_argument("--contracts", action="store_true")
    args = parser.parse_args()
    pins = json.loads((HERE / "helpers.json").read_bytes())
    sys.path.insert(0, str(HERE))
    import domain_check
    domain_check.check(TAGS, pins, args.sdk, ROOT / "tools/serve_responses")
    previous = json.loads((HERE.parent / "serve-history-tool-members-20261221/helpers.json").read_bytes())
    initial = json.loads((HERE / "original-contract.json").read_bytes())
    assert initial["files"] == previous["schemas"] and previous["after"] == pins["before"]
    assert initial["source"] == "93b4c9053e169eceb95739167ac57085a8463ae6"
    table = contract_table()
    assert len(table) == initial["total"] == 427
    for key in ("project", "standard", "bundle"):
        missed = ("tool-country", "tool-region-lf", "tool-domain-lf")
        if key != "project":
            missed += ("tool-city",)
        assert initial["mismatches"][key] == [[label, kind, True] for label, kind, _, ok in table
                                              if not ok and label.endswith(missed)]
    for filename, expected in pins["schemas"].items():
        assert hashlib.sha256((ROOT / "docs" / filename).read_bytes()).hexdigest() == expected
    readback = json.loads((HERE / "readback.json").read_bytes())
    old = json.loads((HERE.parent / "serve-batch-generation-20261221/readback.json").read_bytes())
    assert old["final_archive_sha256"] == readback["previous_archive_sha256"]
    assert old["files"].keys() == readback["files"].keys()
    assert {f for f,h in old["files"].items() if h != readback["files"][f]} == {
        "tools/serve_responses/stream_client.py", "tools/serve_responses/stream_client.mjs"}
    for filename, expected in readback["files"].items():
        assert hashlib.sha256((ROOT / filename).read_bytes()).hexdigest() == expected
    if args.contracts:
        assert contracts() == pins["schemas"]
    if args.before and not args.sdk:
        parser.error("--before requires --sdk")
    for phase, source in [("before", args.before), ("after", ROOT / "tools/serve_responses")]:
        stored = json.loads(gzip.decompress((HERE / (phase + ".json.gz")).read_bytes()))
        totals = check(stored, phase == "before")
        assert dict(totals) == {"valid":3042, ("missed" if phase == "before" else "rejected"):4644}
        if source is None:
            continue
        for name, pin in pins[phase].items():
            assert hashlib.sha256((source / name).read_bytes()).hexdigest() == pin
        if args.sdk:
            assert collect(args.sdk, source) == stored


if __name__ == "__main__":
    verify()

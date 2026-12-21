"""Six SDKs with frozen native search and interpreter history projections."""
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
OPTIONS = ["file_search_call.results", "web_search_call.results", "web_search_call.action.sources",
           "code_interpreter_call.outputs"]


def variants(pages):
    file, web, code = pages[15]["data"][:3]
    result, = file["results"]
    image, = web["results"]
    action = web["action"]
    yield "selected-file", file, True
    yield "selected-web", web, True
    yield "selected-code", code, True
    yield "file-optional", dict(file, queries=[], results=[{}, {"attributes": None}]), True
    attrs = {"type": False, "constructor": "q", "__proto__": 3, "index": True}
    yield "attributes", dict(file, results=[dict(result, attributes=attrs)]), True
    yield "query-type", dict(file, queries=["q", 7]), False
    for k, v in [("file_id", None), ("filename", False), ("score", "1"), ("text", {}),
                 ("extra", 1), ("attributes", {"key": [1]})]:
        yield "file-" + k, dict(file, results=[result, dict(result, **{k:v})]), False
    yield "search", dict(web, action=dict(type="search")), True
    yield "open", dict(web, action=dict(type="open_page", url=None)), True
    yield "find", dict(web, action=dict(type="find_in_page", url="x", pattern="q")), True
    yield "find-missing", dict(web, action=dict(type="find_in_page", url="x")), False
    yield "open-extra", dict(web, action=dict(type="open_page", query="q")), False
    yield "query", dict(web, action=dict(action, query=None)), False
    yield "queries", dict(web, action=dict(action, queries=[True])), False
    for label, source in [("missing", {"type":"url"}), ("wrong", {"type":"x", "url":"x"}),
                          ("extra", {"type":"url", "url":"x", "id":"x"})]:
        yield "source-" + label, dict(web, action=dict(action, sources=action["sources"]+[source])), False
    yield "image-null", dict(web, results=[dict(image, image_width=None, caption=None)]), True
    yield "image-integers", dict(web, results=[dict(image, image_width=2, thumbnail_height=-1)]), True
    for k, v in [("image_url", True), ("source_website_url", None), ("image_height", "2"),
                 ("thumbnail_width", False), ("thumbnail_url", 1), ("caption", []), ("type", "image")]:
        yield "image-" + k, dict(web, results=[image, dict(image, **{k:v})]), False
    yield "missing-source", dict(web, results=[dict(type="image_result", image_url="x")]), False
    yield "code-image", dict(code, outputs=[dict(type="image", url="x")]), True
    for label, child in [("missing", {"type":"logs"}), ("wrong", {"type":"logs", "logs":1}),
                         ("unknown", {"type":"code"}), ("extra", {"type":"image","url":"x","x":0})]:
        yield "code-" + label, dict(code, outputs=code["outputs"]+[child]), False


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
        for mask in range(16):
            for n, item in enumerate(pages[mask]["data"][:3]):
                add("native-%d-%d" % (mask, n), [item], mask)
        prefix = dict(type="compaction", id="prior", encrypted_content="retained")
        for name, item, valid in variants(pages):
            add(name, [prefix, item], 15, ok=valid, multi=inputs and beta)
        add("continue", [pages[15]["data"][0]], 15)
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


def contracts():
    import runpy
    sys.path.insert(0, str(ROOT))
    compare = runpy.run_path(str(HERE.parent / "serve-history-function-contract-20261221/verify.py"))["compare"]
    table = []
    for group in FOLDERS:
        for row in cases(group):
            kind = {"inputs": "agent_history_input_items_list" if row["multi"] else "input_items_list",
                    "conversation": "conversation_items", "single": "conversation_item"}[group]
            table.append((row["name"], kind, json.loads(row["raw"]), row["ok"]))
    result = compare(ROOT / "docs", table)
    for key in ("project", "standard", "bundle"):
        bad = [row[:2] for row, accepted in zip(table, result[key], strict=True) if row[3] != accepted]
        assert not bad, (key, len(bad), bad[:6])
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
    if args.contracts:
        assert contracts() == pins["schemas"]
    if args.before and not args.sdk:
        parser.error("--before requires --sdk")
    for phase, source in [("before", args.before), ("after", ROOT / "tools/serve_responses")]:
        stored = json.loads(gzip.decompress((HERE / (phase + ".json.gz")).read_bytes()))
        totals = check(stored, phase == "before")
        assert dict(totals) == {"valid":4374, ("missed" if phase == "before" else "rejected"):1872}
        if source is None:
            continue
        for name, pin in pins[phase].items():
            assert hashlib.sha256((source / name).read_bytes()).hexdigest() == pin
        if args.sdk:
            assert collect(args.sdk, source) == stored


if __name__ == "__main__":
    verify()

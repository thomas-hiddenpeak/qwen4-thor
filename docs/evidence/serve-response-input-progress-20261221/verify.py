"""Check Responses input progress using recorded pages and in-memory SDK transports."""
import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import gzip
from hashlib import sha256
import json
from pathlib import Path
import runpy
import subprocess
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
BASE = HERE.parent / "serve-input-item-recovery-20261220"
SELECTORS = HERE.parent / "serve-history-selectors-20261221"
TAGS = ("python-2.8.1", "python-2.33.0", "python-3.42.1", "python-3.55.1", "node-6.34.0", "node-7.47.0")


def cases(before, node):
    archive = runpy.run_path(str(BASE/"cases.py"))["cases"]()
    tool, web, log = json.loads(gzip.decompress((SELECTORS/"native.json.gz").read_bytes()))["inputs"][0]["data"][:3]
    rows = []
    for beta in (False, True):
        originals = {r["name"].split("/")[1]:r for r in archive if r["beta"] == beta}
        base = originals["first"]
        front, back = (json.loads(originals[k]["raw"])["data"][0] for k in ("first","explicit"))
        for order in ("asc", "desc"):
            for multi in (False, True):
                prefix = f"{'beta' if beta else 'ordinary'}/{order}/{'multi' if multi else 'default'}/"
                prior = []
                def add(name, items, *, more=False, save=False, code=200, explicit=True, progress=None,
                        reject=False, local=False, legacy=False):
                    query = dict(base["query"], order=order, limit=2)
                    ids = list(prior) if progress is None else progress
                    if not before and not legacy:
                        query["processedIds" if node else "processed_ids"] = ids
                    value = dict(object="list", data=items, first_id=items[0]["id"] if items else "",
                                 last_id=items[-1]["id"] if items else "", has_more=more)
                    label = ("local" if local else "lost" if not code else "rejected" if reject and not before
                             else "missed" if reject else "ok")
                    rows.append(dict(name=prefix+name, id=base["id"], query=query,
                                     code=code, raw=json.dumps(value), beta=beta, multi=multi, save=save,
                                     after=bool(prior) and (before or explicit or legacy),
                                     expected_after=prior[-1] if prior else None, label=label))
                    if save:
                        prior.extend(x["id"] for x in items)

                first, second = (front, back) if order == "asc" else (back, front)
                add("first", [tool, first], more=True, save=True)
                add("second", [second], more=True, save=True, explicit=False)
                add("lost", [web, log], code=0)
                add("old-tool", [web, tool], reject=True)
                add("old-message", [first, web], reject=True, explicit=False)
                add("changed-tool", [dict(tool, queries=["changed"])], reject=True)
                add("cursor-only", [web, tool], legacy=True)
                if not before:
                    add("conflict", [web], progress=prior[:-1], local=True)
                    add("empty-conflict", [web], progress=[], local=True)
                    add("repetition", [web], progress=prior+prior[-1:], local=True)
                    add("malformed", [web], progress=["bad id", prior[-1]], local=True)
                add("explicit-retry", [web, log], save=True)
                add("empty", [], explicit=False)
    return rows


def collect(sdk, source, before):
    def run(tag):
        node = tag.startswith("node")
        command = (["node", BASE/"probe.mjs", source, sdk[tag]] if node else
                   [sdk[tag], "-IB", BASE/"probe.py", source])
        payload = json.dumps(cases(before, node)).encode()
        return json.loads(subprocess.check_output(command, input=payload, timeout=60))
    with ThreadPoolExecutor(max_workers=3) as pool:
        return dict(zip(TAGS, pool.map(run, TAGS), strict=True))


def check(data, before):
    totals = Counter()
    assert set(data) == set(TAGS)
    for tag, results in data.items():
        node = tag.startswith("node")
        modes = ["node"] if node else ["sync", "async_"]
        auth = ["key"] if tag == "python-2.8.1" else ["key", "workload"]
        assert set(results) == {"version", *modes} and results["version"] == tag.split("-")[1]
        probes = cases(before, node)
        for mode in modes:
            assert len(results[mode]) == len(auth)*len(probes)
            for row in probes:
                query = [["limit","2"], ["order",row["query"]["order"]]]
                query += [["include[]", key] for key in row["query"]["include"]]
                if row["beta"]:
                    query.append(["beta","true"])
                if row["expected_after"]:
                    query.append(["after",row["expected_after"]])
                path = "/gateway/v1/responses/"+row["id"]+"/input_items"
                header = "responses_multi_agent=v1" if row["multi"] else None
                label = row["label"]
                trace = [] if label == "local" else [["GET",path,sorted(query),"0",header]]
                value = ("reject" if label in ("local","rejected") else
                         "lost" if label == "lost" else json.loads(row["raw"]))
                for identity in auth:
                    name = identity+"/"+row["name"]
                    actual = results[mode][name]
                    assert actual == dict(trace=trace, outcome=value), (tag, mode, name, actual["trace"], label)
                    totals[label] += 1
    expected = dict(missed=432) if before else dict(rejected=432, local=576)
    assert dict(totals) == dict(expected, ok=720, lost=144), totals
    print("before" if before else "after", dict(totals))


def identities(folder):
    return {name:sha256((folder/name).read_bytes()).hexdigest()
            for name in ("write_client.py", "write_client.mjs", "write_client.d.mts")}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--sdk", type=Path)
    parser.add_argument("--before", type=Path)
    args = parser.parse_args()
    if args.before and not args.sdk:
        parser.error("--before requires --sdk")
    pins = json.loads((HERE/"helpers.json").read_bytes())
    for phase, source in [("before", args.before), ("after", ROOT/"tools/serve_responses")]:
        stored = json.loads(gzip.decompress((HERE/(phase+".json.gz")).read_bytes()))
        check(stored, phase == "before")
        if source is None:
            continue
        assert identities(source) == pins[phase]
        if args.sdk:
            assert collect(json.loads(args.sdk.read_bytes()),source,phase == "before") == stored


if __name__ == "__main__":
    main()

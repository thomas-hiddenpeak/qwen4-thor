"""Check local selectors and single-write recovery without network access."""
from collections import Counter
import gzip
import json
from pathlib import Path
import runpy
import subprocess
import sys

HERE = Path(__file__).resolve().parent
REF = HERE.parent / "serve-tool-followup-recovery-20261221"
PRIOR = HERE.parent / "serve-chat-tool-controls-20261222"
DATA = HERE / "observed.json.gz"
BASE = runpy.run_path(str(REF / "verify.py"))
feedback = runpy.run_path(str(HERE / "feedback.py"))["cases"]


def old_readers(root, samples):
    """All bodies in this set are valid before fault injection."""
    old = root / "tools/serve_responses"
    payload = json.dumps(samples["rows"]).encode()
    py = """
import json,sys
sys.path.insert(0, sys.argv[1])
import stream_client as client
blocked = []
for name, item in json.load(sys.stdin).items():
    p = item["source"]
    try:
        client.verified_response_tool_submission(
            p["resource"], p["results"], item["body"], request=p["request"],
            response_id=p["resource"]["id"], tool_history=p.get("history"),
            confirmed_call_ids=p["confirmed"], conversation_id=item.get("owner"))
    except client.ResponseStreamProtocolError as exc:
        assert "Tool submission differs" in str(exc)
        blocked.append(name)
print(json.dumps(blocked))
"""
    js = """
import {readFileSync} from 'node:fs';
import {pathToFileURL} from 'node:url';
const client = await import(pathToFileURL(process.argv[1]));
const blocked = [];
for (const [name,item] of Object.entries(JSON.parse(readFileSync(0,'utf8')))) {
  const p = item.source;
  try {
    client.verifiedResponseToolSubmission(p.resource,new Map(Object.entries(p.results)),item.body,
      {request:p.request,responseId:p.resource.id,toolHistory:p.history,
       confirmedCallIds:p.confirmed,conversationId:item.owner});
  } catch (e) {
    if (!(e instanceof client.ResponseStreamProtocolError) || !e.message.includes('Tool submission differs')) throw e;
    blocked.push(name);
  }
}
console.log(JSON.stringify(blocked));
"""
    def run(cmd):
        return json.loads(subprocess.check_output(cmd, input=payload, timeout=30))
    return dict(python=run(["python3", "-IB", "-c", py, old]),
                node=run(["node", "--input-type=module", "-e", js, old / "stream_client.mjs"]))


def verify(records, samples):
    pairs = {("beta-" if beta else "") + name: (row, beta)
             for name, row in samples["rows"].items()
             for beta in ([False] if row["mode"] == "append" else [False, True])}
    assert len(pairs) == 70
    for lang in ("python", "node"):
        assert records["blocked"][lang] == list(samples["rows"])
    counts, operations = Counter(), Counter()
    for version in BASE["VERSIONS"]:
        run = records["new"][version]
        assert run["version"] == version.split("-")[1]
        for mode in (["node"] if version.startswith("node-") else ["sync", "async_"]):
            assert run[mode].keys() == pairs.keys()
            for label, (row, beta) in pairs.items():
                result, sent, before, after, value = run[mode][label]
                assert result == row["expected"], (version, mode, label, result)
                counts[result] += 1
                expected = BASE["expected_operation"](label, row, beta, version)
                assert json.dumps(sent, sort_keys=True) == json.dumps(expected, sort_keys=True), label
                operations["first"] += 1
                if len(sent) == 2:
                    operations[sent[1][0]] += 1
                assert before == ([0, False] if row["mode"] in ("resume", "get") else [None, False])
                assert after == ([28, True] if row["mode"] == "resume" and result == "answer" else before)
                if result == "answer":
                    assert json.dumps(value, sort_keys=True) == json.dumps(row["answer"], sort_keys=True)
                elif result == "receipt":
                    assert value == [v["call_id"] for v in row["body"]["items"]]
                else:
                    assert value is None
    print("700 SDK paths", dict(counts), dict(operations))
    assert counts == dict(answer=180, protocol=80, local=400, receipt=40)
    assert operations == dict(first=700, GET=60, POST=240)


def program_fixture():
    item = BASE["cases"]()["rows"]["release/get"]
    body, resource = item["body"], item["source"]["resource"]
    rid = resource["id"]
    caller = dict(type="program", caller_id="parent")
    program = dict(type="program", id="p1", call_id="parent", code="text(794)", fingerprint="seal")
    call = dict(resource["output"][0], caller=caller)
    parent = dict(object="response", id=rid, status="completed", output=[program, call])
    result = dict(type="program_output", id="p2", call_id="parent", status="completed", result="794")
    request = dict(input="go", tools=[dict(type="programmatic_tool_calling"),
                                      dict(resource["tools"][0], allowed_callers=["programmatic"])])
    body["input"][0].update(caller=caller, name=call["name"], namespace="")
    cases = dict(global_name={}, completed=dict(status="completed"), null_status=dict(status=None),
                 wrong=dict(namespace="another"), partial=dict(status="incomplete"),
                 running=dict(status="in_progress"))
    return dict(parent=parent, request=request, body=body, history=dict(inherited=dict(
        previous_response_id=rid, items=parent["output"])), results=item["source"]["results"],
        after=dict(item["reply"], output=[result] + item["reply"]["output"]), answer=item["answer"], cases=cases)


def review():
    from hashlib import sha256
    fixture = program_fixture()
    packs = {"first": "first.json", "new": "readback.json"}
    data = HERE / "review.json.gz"
    records = {} if len(sys.argv) == 3 else json.loads(gzip.decompress(data.read_bytes()))
    for side, filename in packs.items():
        pack = json.loads((HERE / filename).read_bytes())
        if len(sys.argv) == 3:
            root = Path(sys.argv[2]) / side
            sdk = json.loads(Path(sys.argv[1]).read_bytes())
            for path, digest in pack["files"].items():
                assert sha256((root / path).read_bytes()).hexdigest() == digest
            records[side] = {"archive": pack["final_archive_sha256"]}
        assert records[side]["archive"] == pack["final_archive_sha256"]
        for version in BASE["VERSIONS"]:
            py = version.startswith("python-")
            if len(sys.argv) == 3:
                cmd = ([sdk[version], "-IB", HERE / "child.py", root] if py else
                       ["node", HERE / "child.mjs", root, sdk[version]])
                records[side][version] = json.loads(subprocess.check_output(
                    cmd, input=json.dumps(fixture).encode(), timeout=30))
            run = records[side][version]
            assert run["version"] == version.split("-")[1]
            for mode in (["sync", "async_"] if py else ["node"]):
                for beta in (False, True):
                    url = "/v1/responses/" + fixture["after"]["id"] + ("?beta=true" if beta else "")
                    for case in fixture["cases"]:
                        key = ("beta-" if beta else "") + case
                        if case == "wrong" or (side == "new" and case in ("running", "partial")):
                            expected = ["local", []]
                        else:
                            expected = ["answer" if side == "new" else "read", [url]]
                        assert run[mode][key] == expected, (side, mode, key, run[mode][key])
    if len(sys.argv) == 3:
        (Path(sys.argv[2]) / data.name).write_bytes(gzip.compress(json.dumps(records).encode(), mtime=0))
    print("120 program comparisons, 60 valid answers, 60 local rejections")


def main():
    review()
    prior, current = [json.loads((folder / "readback.json").read_bytes()) for folder in (PRIOR, HERE)]
    assert current["previous_archive_sha256"] == prior["final_archive_sha256"]
    changed = sorted(k for k, v in current["files"].items() if prior["files"][k] != v)
    assert changed == current["changed"] == ["tools/serve_responses/stream_client." + ext for ext in ("mjs", "py")]
    samples = feedback(BASE["cases"]())
    if len(sys.argv) == 3:
        sdk, root = map(Path, sys.argv[1:])
        from hashlib import sha256
        for path, digest in prior["files"].items():
            assert sha256((root / "old" / path).read_bytes()).hexdigest() == digest
        records = dict(blocked=old_readers(root / "old", samples))
        records.update(BASE["collect"](json.loads(sdk.read_bytes()), root, samples, {"new": current}))
        records["packages"] = [prior["final_archive_sha256"], current["final_archive_sha256"]]
        (root / "observed.json.gz").write_bytes(gzip.compress(
            json.dumps(records, sort_keys=True, separators=(",", ":")).encode(), mtime=0))
    else:
        assert len(sys.argv) == 1
        records = json.loads(gzip.decompress(DATA.read_bytes()))
    assert records["packages"] == [prior["final_archive_sha256"], current["final_archive_sha256"]]
    verify(records, samples)
    first = json.loads(gzip.decompress((HERE / "first.json.gz").read_bytes()))
    assert first["packages"] == [records["packages"][0], json.loads((HERE / "first.json").read_bytes())["final_archive_sha256"]]
    assert first["new"] == records["new"]


if __name__ == "__main__":
    main()

"""Check Upload completion against the release record using installed SDKs in memory."""
import base64
import gzip
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
VERSIONS = ["python-" + v for v in ("2.8.1", "2.33.0", "3.42.1", "3.55.1")]
VERSIONS += ["node-6.34.0", "node-7.47.0"]


def fixture():
    proof = json.loads((HERE.parent / "serve-upload-media-parameters-20261212/thor.json").read_bytes())
    source = (ROOT / proof["source"]).read_bytes()
    assert len(source) == proof["bytes"] == 9103
    assert sha256(source).hexdigest() == proof["source_sha256"]
    complete = [r["data"] for r in proof["requests"] if r["action"] == "complete"]
    assert complete[0] == complete[1]
    value = complete[0]
    assert value["id"] == proof["durable"]["upload"]["id"]
    assert value["file"]["id"] == proof["restored"]["file"]["id"]
    request = dict(filename="issued.json", bytes=len(source), mime_type=proof["declared_mime"],
                   purpose="assistants")
    path = HERE.parent / "serve-file-recovery-20261217/observation.json.gz"
    record = json.loads(gzip.decompress(path.read_bytes()))
    caps = json.loads(base64.b64decode(record["base64"]["capabilities.wire"]))
    return dict(request=request, caps={"uploads": caps["uploads"]}, original=value,
                data=base64.b64encode(source).decode(), digest=proof["source_sha256"])


def cases(control):
    tests = {"success": 2, "substituted": 2 if control else 1, "reversed": 2}
    if not control:
        tests.update(unknown=2, pending=1, cancelled=1, expired=1, missing=2, late=2,
                     truncated=2, unavailable=0, digest=0, identity=0, conflict=1,
                     changed=1, gone=2)
    return tests


def collect(paths, control=False):
    tools = json.loads(paths.read_bytes())
    assert set(tools) == set(VERSIONS)
    data = json.dumps(dict(fixture(), cases=cases(control), control=control)).encode()
    rows = {}
    for tag, path in tools.items():
        node = tag.startswith("node-")
        cmd = (["node", HERE / "probe.mjs", path, tag] if node else
               [path, "-IB", HERE / "probe.py", tag])
        result = json.loads(subprocess.check_output(cmd, cwd=ROOT, input=data, timeout=30))
        modes = {"node": result} if node else result
        for mode, observations in modes.items():
            rows[tag + "-" + mode] = observations
    return rows


def expected(node, control):
    invalid = "TypeError" if node else "ValueError"
    outcomes = dict(success="ok", unknown="ok", missing="NotFoundError", conflict="ConflictError",
                    gone="APIError" if node else "APIStatusError", late="Error" if node else "ReadError")
    if control:
        outcomes["substituted"] = "ok"
    rows = {}
    for key, requests in cases(control).items():
        outcome = outcomes.get(key, invalid)
        rows[key] = [outcome, requests, outcome == "ok"]
        if not node:
            rows[key].append(int(requests == 2 and key not in ("missing", "gone")))
    return rows


def verify():
    fixture()
    for control in (True, False):
        filename = "before.json.gz" if control else "after.json.gz"
        rows = json.loads(gzip.decompress((HERE / filename).read_bytes()))
        checks = {}
        for tag in VERSIONS:
            node = tag.startswith("node-")
            for mode in (("node",) if node else ("sync", "async")):
                checks[tag + "-" + mode] = expected(node, control)
        assert rows == checks
        total = [v for group in rows.values() for v in group.values()]
        lookups = sum(v[1] >= 1 for v in total)
        downloads = sum(v[1] == 2 for v in total)
        accepted = sum(v[2] for v in total)
        assert (len(total), lookups, downloads, accepted) == ((30, 30, 30, 20) if control else (160, 130, 70, 20))
        if len(sys.argv) == 2:
            assert collect(Path(sys.argv[1]), control) == rows
        else:
            assert len(sys.argv) == 1
        print(filename, len(total), "cases,", lookups, "lookups,", downloads, "downloads,", accepted, "accepted")


if __name__ == "__main__":
    verify()

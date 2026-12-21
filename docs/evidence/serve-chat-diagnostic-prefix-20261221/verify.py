"""Recheck all recorded classifications and replay the local Python parser."""
from collections import Counter
from hashlib import sha256
import gzip
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import matrix


def expected(sdk, case, fixed):
    if case == "control":
        return ["match", 1]
    if case == "live":
        return ["remote" if sdk == "python" else "sdk-error", 1]
    if not fixed:
        invalid = {"bad-duplicate", "bad-late"}
        if sdk != "python":
            invalid.update({"bad-code", "bad-name", "bad-mixed"})
        return ["invalid" if case in invalid else "remote", 0]
    if case.startswith("bad-"):
        return ["invalid", 0]
    if case.startswith("conflict-"):
        return ["conflict", 1]
    assert case.startswith("ok-")
    return ["match", 1]


def verify(fixed):
    name = "after" if fixed else "before"
    data = json.loads(gzip.decompress((HERE / (name + ".json.gz")).read_bytes()))
    assert data.keys() == {"python", "node-6.34.0", "node-7.47.0"}
    if fixed:
        assert matrix.collect()["python"] == data["python"]
    for sdk, groups in data.items():
        assert groups.keys() == {"keyed", "tool", "multi", "parallel", "refusal", "speech"}
        counts = Counter()
        for group, outcomes in groups.items():
            assert outcomes.keys() == data["python"][group].keys()
            for label, pair in outcomes.items():
                method, case = label.split("/")
                assert method in ("GET", "POST")
                assert pair == expected(sdk, case, fixed), (sdk, group, label, pair)
                counts[case.split("-")[0]] += 1
        assert counts == dict(control=12, ok=84, conflict=62, bad=132, live=6)
        print(name, sdk, sum(counts.values()), "cases verified")


if __name__ == "__main__":
    assert __debug__
    original = json.loads((matrix.SOURCE / "change-validation.json").read_bytes())
    native = json.loads((HERE / "native-scope.json").read_bytes())["files"]
    assert native.keys() == {p for p in original["inputs"] if p.startswith(("src/", "include/"))}
    for path, pins in native.items():
        assert original["inputs"][path] == pins["old"]
        data = (HERE.parents[2] / path).read_bytes()
        assert sha256(data).hexdigest() == pins["current"]
        if pins["old"] != pins["current"] and path != "include/q4t/server/http_response.h":
            start, end = (s.encode() for s in pins["markers"])
            offset = data.index(start)
            assert sha256(data[offset:data.index(end, offset)]).hexdigest() == pins["section_sha256"]
    archive = json.loads((HERE / "readback.json").read_bytes())
    previous = HERE.parent / "serve-computer-actions-20261221/readback.json"
    old = json.loads(previous.read_bytes())
    assert archive["previous_archive_sha256"] == old["final_archive_sha256"]
    assert archive["changed"] == ["tools/examples/chat_client.py", "tools/examples/js/chat_client.mjs"]
    assert sorted(p for p, digest in old["files"].items()
                  if archive["files"][p] != digest) == archive["changed"]
    for path, digest in archive["files"].items():
        assert sha256((HERE.parents[2] / path).read_bytes()).hexdigest() == digest
    for phase in ("before", "after"):
        def read(name):
            return json.loads(gzip.decompress((HERE / (name + ".json.gz")).read_bytes()))
        assert read("standalone-" + phase) == read(phase)
    before = json.loads((HERE / "audit-before.json").read_bytes())
    after = json.loads((HERE / "audit-after.json").read_bytes())
    expected_history = {f"{group}-{name}": "allow" if name == "valid" else "invalid"
                for group in (2, 3, 4, "utf8")
                for name in (("valid", "malformed", "truncated") if group == "utf8"
                             else ("valid", "twice", "end"))}
    assert before == dict.fromkeys(expected_history, "allow") and after == expected_history
    print("both client archives, 12 history and UTF-8 cases verified")
    verify(False)
    verify(True)

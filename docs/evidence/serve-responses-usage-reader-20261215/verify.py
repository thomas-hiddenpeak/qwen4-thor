"""Reconstruct real replay inputs and check SDK observations, cursor positions and distribution."""
from hashlib import sha256
import gzip
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(HERE))
from replay import REGISTERED, TRANSPORT, VERSIONS, cases, dispatch_cases


def read(path):
    return json.loads(path.read_bytes())


def verify_rows(label, rows, before, current):
    digest = sha256(json.dumps(rows).encode()).hexdigest()
    assert before["input_sha256"] == current["input_sha256"] == digest
    assert set(before["results"]) == set(current["results"]) == VERSIONS
    assert len(rows) == (176 if label == "media" else 44)
    assert sum(row["valid"] for row in rows.values()) == (16 if label == "media" else 4)
    for version in VERSIONS:
        old, new = before["results"][version], current["results"][version]
        assert old.keys() == new.keys() == rows.keys()
        for key, row in rows.items():
            role, channel, variant = key.split("/")
            assert role in ("primary", "fallback")
            valid = variant in ("original", "split")
            assert row["valid"] is valid
            accepted, rejected = {
                "get": (None, None), "dispatch": (None, None), "sse": (19, 1),
                "recover": (1, 1), "suffix": (19, 18),
            }[channel]
            assert old[key] == [True, accepted], (version, key, old[key])
            assert new[key] == [valid, accepted if valid else rejected], (version, key, new[key])


def main():
    previous = read(REGISTERED / "packages.json")
    publication = read(REGISTERED.parent / "issued.json")["publication"]
    plan = read(HERE / "plan.json")
    assert plan["format"] == "q4t-incremental-distribution-v2"
    assert publication["publication_revision"] == plan["publication_revision"] == 784
    assert set(plan["roles"]) == {"primary", "fallback"}
    hashes = {name: sha256((ROOT / "tools/serve_responses" / name).read_bytes()).hexdigest()
              for name in ("stream_client.py", "stream_client.mjs")}
    prior = read(HERE / "media-before.json")["readers"]
    assert prior.keys() == hashes.keys()
    for role, source in plan["roles"].items():
        package = previous[role]
        assert publication[role] == source["manifest"] == package["manifest_sha256"]
        assert len(source["files"]) == 203 and len(source["changes"]) == 2
        for name, pin in hashes.items():
            file = "tools/serve_responses/" + name
            member = "engine/clients/" + file
            assert source["changes"][member] == package["client_files"][file] == prior[name]
            assert source["files"][member] == pin != prior[name]
    for label, inputs in (("media", cases()), ("tool", dispatch_cases())):
        before, after = (read(HERE / (label + "-" + key + ".json")) for key in ("before", "current"))
        assert before["readers"] == prior and after["readers"] == hashes
        verify_rows(label, inputs, before, after)
    historic, reference = read(HERE / "legacy.json"), read(TRANSPORT / "current.json")
    for key in ("valid", "results"):
        assert historic[key] == reference[key]
    assert all(historic["readers"][name] == pin for name, pin in hashes.items())
    assert len(historic["valid"]) == 12 and set(historic["results"]) == VERSIONS
    assert all(len(items) == 35 for items in historic["results"].values())
    python = (HERE / "python.log").read_text().splitlines()
    assert sum(line.endswith(" ... ok") for line in python) == 81 and python[-1] == "OK"
    node = (HERE / "node.log").read_text().splitlines()
    assert all("ℹ " + name in node for name in ("pass 77", "fail 0", "skipped 0"))
    initial = gzip.decompress((HERE / "node-initial.log.gz").read_bytes()).decode()
    assert "ℹ fail 1" in initial and "actual: null" in initial and "expected: undefined" in initial
    print("Verified Responses usage across six SDKs, both packages, 220 cases and 35 historical replays per SDK.")


if __name__ == "__main__":
    main()

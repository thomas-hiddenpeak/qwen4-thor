"""Verify the registered baseline and replay the affected reader contracts offline."""
import hashlib
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from limits import matrix, read, transport

ROOT = HERE.parents[2]
RELEASE = HERE.parent / "serve-inference-contract-release-20261214"


def load(name):
    return json.loads((HERE / name).read_bytes())


def main():
    baseline = load("baseline.json")
    packages = load(RELEASE / "registration/packages.json")
    publication = load(RELEASE / "issued.json")["publication"]
    assert publication["publication_revision"] == baseline["revision"] == 782
    assert set(baseline["packages"]) == set(packages) == {"primary", "fallback"}
    prior = load(HERE.parent / "serve-response-text-replay-20261214/change-validation.json")["inputs"]
    for role, package in packages.items():
        assert baseline["packages"][role] == publication[role] == package["manifest_sha256"]
        for ext in ("py", "mjs"):
            name = "tools/serve_responses/stream_client." + ext
            digest = baseline["files"][name]
            assert digest == package["client_files"][name] == prior[name]
            assert digest != hashlib.sha256((ROOT / name).read_bytes()).hexdigest()

    rows = matrix()
    expected = {name: row["valid"] for name, row in rows.items()}
    assert len(rows) == 63 and sum(expected.values()) == 32
    assert load("before.json") == dict.fromkeys(rows, True)
    for mode in ("json", "stream", "suffix", "lookup"):
        key = lambda name: name + "-" + mode
        for name in ("parallel-False", "missing-required", "missing-subset", "error", "incomplete_details"):
            assert not expected[key(name)]
        for name in ("parallel-True", "parallel-None", "optional", "refusal"):
            assert expected[key(name)]
        for left, right in (("parallel-False", "parallel-True"), ("missing-subset", "optional")):
            for field in ("events", "resource"):
                assert rows[key(left)][field] == rows[key(right)][field]
    for family in ("function", "custom"):
        assert not expected["named-" + family] and not expected["missing-" + family]
        assert expected["allowed-" + family] and expected["single-" + family]
        assert expected["child-" + family] and expected["async-" + family]
        output = rows["named-" + family]["resource"]["output"]
        assert len(output) == len({item["call_id"] for item in output}) == 2
        assert output == rows["allowed-" + family]["resource"]["output"]
    assert not any(expected[k] for k in ("limit-only", "warm-call", "inherited", "wrong-object", "null-object"))
    assert all(expected[k] for k in ("native-tls", "native-answer", "host-budget", "truncated", "warm"))
    assert read(ROOT / "tools/serve_responses", "after") == load("after.json") == expected
    assert {key: row["valid"] for key, row in transport().items()} == expected
    sdk = load("sdk.json")
    assert set(sdk) == {"python-2.8.1", "python-2.33.0", "python-3.42.1", "python-3.55.1",
                        "node-6.34.0", "node-7.47.0"}
    assert all(verdicts == expected for verdicts in sdk.values())
    print("63 Responses cases across sync, async and Node readers. 32 accepted, 31 rejected. Six SDK records agree.")


if __name__ == "__main__":
    main()

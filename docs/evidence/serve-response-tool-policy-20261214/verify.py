"""Check request-aware native tool policy and retained SDK decisions offline."""
import hashlib
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from replay import BINDING, PREVIOUS, ROOT, matrix, read, transport


def load(path):
    return json.loads(path.read_bytes())


def main():
    cases = matrix()
    expected = {k: row["valid"] for k, row in cases.items()}
    assert len(cases) == 50 and sum(expected.values()) == 21
    assert load(HERE / "before.json") == dict.fromkeys(expected, True)
    assert read(ROOT / "tools/serve_responses", "after") == load(HERE / "after.json") == expected
    for denied in ("none", "wrong-family", "different-member", "ambiguous", "unlisted",
                   "program-only", "caller-denied", "missing-async", "dynamic-none",
                   "program-off", "no-parent", "ended-parent", "lookup-False", "suffix-False"):
        assert not expected[denied]
    for name in ("qualified", "unique-short", "inherited", "listed", "caller-allowed",
                 "dynamic-same-choice", "late-program", "allow-program", "lookup-True", "suffix-True"):
        assert expected[name]
    for policy in ("none", "qualified", "different-member", "listed", "unlisted", "ambiguous"):
        assert cases[policy]["events"] == cases["qualified"]["events"]
    for name, row in cases.items():
        if name.startswith("tls-"):
            assert row["valid"] and row["resource"]["status"] == "completed"
    assert len(load(BINDING / "result.json")["business"]["requests"]) == 19
    versions = load(HERE / "sdk.json")
    assert set(versions) == {"python-2.8.1", "python-2.33.0", "python-3.42.1", "python-3.55.1",
                             "node-6.34.0", "node-7.47.0"}
    assert {k: v["valid"] for k, v in transport().items()} == expected
    assert all(row == expected for row in versions.values())
    prior = load(PREVIOUS / "change-validation.json")
    assert load(HERE / "baseline.json") == {n: prior["inputs"][n] for n in (
        "tools/serve_responses/stream_client.py", "tools/serve_responses/stream_client.mjs")}
    for path, digest in load(HERE / "baseline.json").items():
        assert hashlib.sha256((ROOT / path).read_bytes()).hexdigest() != digest
    print("Three native reader paths and six local SDK transports agreed on 21 accepts and 29 rejections.")


if __name__ == "__main__":
    main()

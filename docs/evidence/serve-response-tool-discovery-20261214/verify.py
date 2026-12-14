"""Verify the measured reader identities and replay tool discovery contracts offline."""
import hashlib
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from discovery import matrix, originals, read, transport

ROOT = HERE.parents[2]
RELEASE = HERE.parent / "serve-inference-contract-release-20261214"
LIMITS = HERE.parent / "serve-responses-call-limits-20261214"


def load(name):
    return json.loads((HERE / name).read_bytes())


def verify_baseline():
    baseline = load("baseline.json")
    packages = load(RELEASE / "registration/packages.json")
    issued = load(RELEASE / "issued.json")["publication"]
    prior = load(LIMITS / "change-validation.json")["inputs"]
    installed = load(LIMITS / "baseline.json")
    assert issued["publication_revision"] == baseline["revision"] == installed["revision"] == 782
    assert set(baseline["installed"]) == set(packages) == {"primary", "fallback"}
    for role, package in packages.items():
        assert baseline["packages"][role] == issued[role] == package["manifest_sha256"]
        for ext in ("py", "mjs"):
            name = "tools/serve_responses/stream_client." + ext
            digest = baseline["installed"][role][name]
            assert digest == installed["files"][name] == package["client_files"][name]
            assert baseline["files"][name] == prior[name] != digest
            assert hashlib.sha256((ROOT / name).read_bytes()).hexdigest() not in (prior[name], digest)


def main():
    verify_baseline()
    real = originals()
    assert len(real) == len({r["resource"]["id"] for r in real.values()}) == 9
    assert sum(len(r["events"]) for r in real.values()) == 63
    for first, second in (("server-function", "server-function-answer"),
                          ("server-custom", "server-custom-answer"),
                          ("client-search", "client-loaded"),
                          ("client-loaded", "client-function-answer"),
                          ("additional-tools", "additional-function-answer")):
        resource, request = real[first]["resource"], real[second]["request"]
        call, result = resource["output"][-1], request["input"][0]
        assert call["call_id"] and call["call_id"] == result["call_id"]
        assert call["type"].removesuffix("_call") + (
            "_output" if first == "client-search" else "_call_output") == result["type"]
        if first == "server-custom":
            assert request["conversation"] and request["conversation"] == real[first]["request"]["conversation"]
        else:
            assert request["previous_response_id"] == resource["id"]
    rows = matrix()
    expected = {k: v["valid"] for k, v in rows.items()}
    assert len(rows) == 76 and sum(expected.values()) == 18 and all(expected[k] for k in real)
    assert load("before.json") == load("installed.json") == dict.fromkeys(rows, True)
    for kind in ("function", "custom"):
        for mode in (("json",) if kind == "function" else ("json", "stream", "lookup", "suffix")):
            suffix = "-" + kind + "-" + mode
            assert expected["keep" + suffix]
            for prefix in ("invented", "undeferred", "async", "caller", "wrong-path"):
                assert not expected[prefix + suffix]
            for prefix in ("invented", "undeferred"):
                for field in ("resource", "events"):
                    assert rows[prefix + suffix][field] == rows["keep" + suffix][field]
        assert expected["qualified-" + kind]
        for prefix in ("before-activation-", "no-load-", "orphan-", "unanswered-", "wrong-executor-"):
            assert not expected[prefix + kind]
    assert expected["matched-client"] and expected["last-replacement"]
    assert not any(expected[k] for k in ("unmatched-client", "denied-by-replacement", "ignored-incomplete",
                                         "missing-addition", "lookup-mismatch", "client-double"))
    assert read(ROOT / "tools/serve_responses", "after") == load("after.json") == expected
    assert {k: v["valid"] for k, v in transport().items()} == expected
    sdk = load("sdk.json")
    assert set(sdk) == {"python-2.8.1", "python-2.33.0", "python-3.42.1", "python-3.55.1",
                        "node-6.34.0", "node-7.47.0"}
    assert all(verdicts == expected for verdicts in sdk.values())
    checks = load("checks.json")
    assert "Ran 46 tests" in "".join(checks["python-final.log"]) and checks["python-final.log"][-1] == "OK\n"
    assert "# pass 43\n" in checks["node-final.log"] and "# fail 0\n" in checks["node-final.log"]
    print("9 native exchanges, 63 stream cut points, 18 accepted and 58 rejected by all readers. "
          "Six recorded SDK results agree.")


if __name__ == "__main__":
    main()

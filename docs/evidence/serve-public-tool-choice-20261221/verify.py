"""Check the recorded local request decisions against all three native plans."""
import gzip
import hashlib
import json
from pathlib import Path
import re
import runpy

HERE = Path(__file__).resolve().parent


def verify_beta():
    link = json.loads((HERE / "preparation-link.json").read_bytes())
    assert link["inputs"]["probe.cpp"] == hashlib.sha256((HERE / "probe.cpp").read_bytes()).hexdigest()
    samples = list(runpy.run_path(str(HERE / "beta.py"))["cases"]())
    expected = {name: ok for name, ok, _ in samples}
    assert len(samples) == len(expected) == 158 and sum(expected.values()) == 73
    lines = gzip.decompress((HERE / "beta-plan.txt.gz").read_bytes()).decode().splitlines()
    assert len(lines) == 4 * len(samples)
    for i, (name, ok, _) in enumerate(samples):
        # Explicit agent configuration only belongs on beta creation.
        normal, _, beta, _ = lines[4*i:4*i+4]
        assert normal.startswith("invalid_request multi_agent")
        assert (beta == "OK") is ok, name
    for stage in ("before", "after"):
        checks = json.loads(gzip.decompress((HERE / f"beta-{stage}.json.gz").read_bytes()))
        name = "agent_history_response_create"
        assert set(checks) == {name, "bundle/" + name}
        for decisions in checks.values():
            assert decisions.keys() == expected.keys()
            assert all(type(v) is bool and (v or not expected[k]) for k, v in decisions.items())
            assert sum(v and not expected[k] for k, v in decisions.items()) == (
                53 if stage == "before" else 0)
    print("158 explicit beta create requests, 2 validators, 53 false accepts fixed")


def verify():
    samples = list(runpy.run_path(str(HERE / "cases.py"))["cases"]())
    wire = (HERE / "inputs.jsonl").read_text().splitlines()
    assert list(map(json.loads, wire)) == [obj for _, _, obj in samples]
    expected = {name: ok for name, ok, _ in samples}
    assert len(expected) == len(samples) == 76 and sum(expected.values()) == 34
    lines = (HERE / "native.txt").read_text().splitlines()
    assert len(lines) == 4 * len(samples)
    for i, (name, ok, _) in enumerate(samples):
        create, register, count, history = lines[4*i:4*i+4]
        assert create == register == count, name
        assert create.startswith("OK ") is ok and history == "INPUT 1", name
    channels = {"responses", "input_tokens"}
    for name in ("response_create", "input_tokens_request"):
        for prefix in ("", "agent_history_"):
            channels.update({prefix + name, "bundle/" + prefix + name})
    for stage in ("before", "after"):
        checks = json.loads(gzip.decompress((HERE / (stage + ".json.gz")).read_bytes()))
        assert set(checks) == channels
        for path, decisions in checks.items():
            assert decisions.keys() == expected.keys() and all(
                type(value) is bool for value in decisions.values())
            if stage == "after":
                assert decisions == expected, path
            else:
                assert sum(ok and not expected[k] for k, ok in decisions.items()) == 36
                assert sum(not ok and expected[k] for k, ok in decisions.items()) == 3
    verify_beta()
    pins = json.loads((HERE / "pinned.json").read_bytes())
    assert set(pins) == {"python-2.8.1", "python-2.33.0", "python-3.42.1",
                         "python-3.55.1", "node-6.34.0", "node-7.47.0"}
    for tag, item in pins.items():
        assert item["local_shell_declaration"] is True
        assert item["direct_local_shell_in_choice"] is False
        assert item["typed_choices"] == ["shell", "apply_patch", "allowed_tools"]
        assert len(item["files"]) == (5 if tag.startswith("python-") else 2)
        assert all(re.fullmatch("[a-f0-9]{64}", value) for value in item["files"].values())
    print("76 requests, 3 native plans, 10 local validators, 39 disagreements fixed, 6 SDK pins")


if __name__ == "__main__":
    assert __debug__
    verify()

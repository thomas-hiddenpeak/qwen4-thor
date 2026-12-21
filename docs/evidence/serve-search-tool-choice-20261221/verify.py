"""Verify offline search selection evidence, including delayed constraints."""
import gzip
import hashlib
import json
from pathlib import Path
import runpy

HERE = Path(__file__).resolve().parent


def load(name):
    return gzip.decompress((HERE / (name + ".gz")).read_bytes())


def verify():
    samples = list(runpy.run_path(str(HERE / "cases.py"))["cases"]())
    wire = load("inputs.jsonl").splitlines()
    assert [json.loads(s) for s in wire] == [obj for _, _, obj in samples]
    expected = {name: ok for name, ok, _ in samples}
    assert len(expected) == len(samples) == len(set(wire)) == 144
    assert sum(expected.values()) == 63
    lines = load("ready.txt").decode().splitlines()
    assert len(lines) == 4 * len(samples)
    late = set()
    for i, (name, ok, _) in enumerate(samples):
        row = lines[4*i:4*i+4]
        assert len(set(row)) == 1 and (row[0] == "OK") is ok, name
        if row[0].startswith("invalid_output_constraint "):
            late.add(name)
        elif not ok:
            assert row[0].startswith("invalid_request tool_choice")
    early = json.loads(load("early.json"))
    assert len(early) == 15 and len(late) == 14
    assert {r["case"] for r in early} == late
    for record in early:
        create, register, count, history = record["raw_lines"]
        assert create == register == count
        assert create.startswith("OK ") and history == "INPUT 1"
    channels = {"responses", "input_tokens"}
    for key in ("response_create", "input_tokens_request"):
        for prefix in ("", "agent_history_"):
            channels.update({prefix + key, "bundle/" + prefix + key})
    for stage in ("before", "after"):
        checks = json.loads(load(stage + ".json"))
        assert set(checks) == channels
        for path, decisions in checks.items():
            assert decisions.keys() == expected.keys() and all(
                type(v) is bool for v in decisions.values())
            if stage == "after":
                assert decisions == expected, path
            else:
                false_accept = sum(v and not expected[k] for k, v in decisions.items())
                false_reject = sum(not v and expected[k] for k, v in decisions.items())
                assert (false_accept, false_reject) == (
                    (64, 12) if "input_tokens" in path else (76, 0))
    web = json.loads((HERE / "web-cpu-source.json").read_bytes())
    files = json.loads(load("web-cpu.json"))
    assert set(files) == {"config.json", "chat.json", "chat.wire", "response.json",
                          "response.wire", "response-included.json", "response-included.wire"}
    assert web["sha256"] == {k: hashlib.sha256(v.encode()).hexdigest() for k, v in files.items()}
    assert web["test_result"][-1] == "4 tests, 4 passed, 0 failed, 0 skipped"
    previous = HERE.parent / "serve-public-tool-choice-20261221"
    assert web["link"]["linked"] == json.loads((previous / "preparation-link.json").read_bytes())["linked"]
    print("144 search requests, 4 native preparation modes, 10 local validators, 14 late rejections")


if __name__ == "__main__":
    assert __debug__
    verify()

"""Check retained planning and preflight results without a service or SDK."""
import gzip
import json
from pathlib import Path
import runpy

HERE = Path(__file__).resolve().parent


def read(name):
    return gzip.decompress((HERE / (name + ".gz")).read_bytes()).decode()


def verify():
    assert __debug__
    rows = list(runpy.run_path(str(HERE / "cases.py"))["cases"]())
    expected = {name: ok for name, ok, _ in rows}
    assert len(expected) == len(rows) == 82 and sum(expected.values()) == 34
    lines = read("inputs.jsonl").splitlines()
    assert lines == [json.dumps(obj, separators=(",", ":")) for _, _, obj in rows]
    assert len(set(lines)) == len(rows)
    plans = read("ready.txt").splitlines()
    assert len(plans) == len(rows) * 4
    for i, (name, ok, _) in enumerate(rows):
        group = plans[4*i:4*i+4]
        assert len(set(group)) == 1 and (group[0] == "OK") == ok, name
        assert ok or group[0].startswith(("invalid_request ", "invalid_output_constraint ")), name
    channels = {"responses", "input_tokens"} | {
        bundle + mode + root for bundle in ("", "bundle/")
        for mode in ("", "agent_history_")
        for root in ("response_create", "input_tokens_request")}
    for filename, count in (("initial-cc9e830cc", 36), ("before", 32), ("after", 0)):
        result = json.loads(read(filename + ".json"))
        assert set(result) == channels
        for channel, flags in result.items():
            assert flags.keys() == expected.keys() and all(type(x) is bool for x in flags.values())
            assert all(flags[k] for k in expected if expected[k]), channel
            assert sum(flags[k] for k in expected if not expected[k]) == count, channel
        print(filename, len(rows), "requests,", len(channels), "surfaces,", count, "false accepts each")

    rows = list(runpy.run_path(str(HERE / "review_cases.py"))["cases"]())
    expected = {name: ok for name, ok, _ in rows}
    assert len(rows) == len(expected) == 24 and sum(expected.values()) == 12
    assert read("review-inputs.jsonl").splitlines() == [
        json.dumps(obj, separators=(",", ":")) for _, _, obj in rows]
    plans = read("review-ready.txt").splitlines()
    assert len(plans) == len(rows)*4
    for i, (name, ok, _) in enumerate(rows):
        group = plans[4*i:4*i+4]
        assert len(set(group)) == 1
        if name in ("memory/direct/null", "memory/update/null"):
            assert ok and group[0].startswith("invalid_request ") and ".container.memory_limit " in group[0]
        else:
            assert (group[0] == "OK") == ok, name
    for filename in ("before", "after"):
        result = json.loads(read("review-" + filename + ".json"))
        assert set(result) == channels
        for flags in result.values():
            assert flags == {k: (ok or (filename == "before" and not k.startswith("memory/")))
                             for k, ok in expected.items()}
    print("review: 8 false accepts fixed per surface, 2 native null rejections retained for #1175")


if __name__ == "__main__":
    verify()

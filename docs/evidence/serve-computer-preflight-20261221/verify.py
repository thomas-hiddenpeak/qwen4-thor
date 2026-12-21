"""Check frozen decisions against the recorded parent, outcome and source."""
import json
from pathlib import Path
import runpy

HERE = Path(__file__).resolve().parent


def verify():
    cases = runpy.run_path(str(HERE / "replay.py"))["cases"]
    expected = []
    for case, mode, status, request, history in cases():
        assert status in (200, 400)
        if mode == "parent":
            assert request["previous_response_id"] and history is None
        if mode == "history":
            assert len(history) == 1 and history[0]["type"] == "computer_call"
        for surface in ("responses", "input_tokens"):
            expected.append(dict(case=case, mode=mode, surface=surface, status=status,
                                 valid=(mode == "parent" or status == 200)))
    assert len({(r["case"], r["mode"], r["surface"]) for r in expected}) == len(expected) == 40
    assert json.loads((HERE / "before.json").read_bytes()) == [dict(r, valid=True) for r in expected]
    assert json.loads((HERE / "after.json").read_bytes()) == expected
    assert sum(r["mode"] == "parent" for r in expected) == 10
    assert sum(not r["valid"] for r in expected) == 16
    failed = (HERE / "prefix-review.txt").read_text()
    fixed = (HERE / "prefix-fixed.txt").read_text()
    assert "FAILED (failures=12)" in failed and failed.count("FAIL: test_computer_")==12
    assert fixed.count(" ... ok")==4 and fixed.strip().endswith("OK")
    cases = [json.loads(line)["input"][1]["output"] for line in (HERE/"sources.jsonl").read_text().splitlines()]
    assert [c["file_id"] for c in cases[:4]] == ["a"*128, "a"*129, "bad id", "a/b"]
    assert cases[4]["image_url"] is None and cases[5]["file_id"] is None
    assert (HERE/"sources.txt").read_text().splitlines()[3::4] == (
        ["INPUT 2"] + ["input[1].output.file_id Invalid image file ID"] * 3 +
        ["input[1].output.image_url Expected text", "input[1].output.file_id Expected text"])
    print("40 local checks. 16 conflicts rejected, 14 valid, 10 parent-only requests left for the server.")


if __name__ == "__main__":
    assert __debug__
    verify()

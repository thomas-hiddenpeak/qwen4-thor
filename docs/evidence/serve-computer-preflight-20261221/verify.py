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
    print("40 local checks. 16 conflicts rejected, 14 valid, 10 parent-only requests left for the server.")


if __name__ == "__main__":
    assert __debug__
    verify()

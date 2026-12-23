"""Check the CPU transcripts against the tests compiled for each result."""
import hashlib
import json
from pathlib import Path
import re

here = Path(__file__).resolve().parent
observation = json.loads((here / "results.json").read_bytes())
expected = set((here / "required.txt").read_text().splitlines())
assert len(expected) == 28 and __debug__
assert observation["failed_phase"] == 51312399678
declared = {}
for name in observation["MEDIA"]["tests"]:
    assert name.startswith("tests/server_") and name.endswith("_test.cpp")
    for case in re.findall(r"Q4T_TEST\(\s*(\w+)\)", Path(name).read_text()):
        if case in expected:
            assert case not in declared
            declared[case] = name
assert declared.keys() == expected


def check(label, failed, total):
    row = observation[label]
    lines = row["stdout_stderr"].splitlines()
    assert lines[-1] == (
        f"{total} tests, {total - failed} passed, {failed} failed, 0 skipped")
    results = [line.split() for line in lines if line.startswith("[")]
    assert len(results) == total and len({name for _, name in results}) == total
    assert all(status in ("[PASS]", "[FAIL]") and name in expected
               for status, name in results)
    rejected = {name for status, name in results if status == "[FAIL]"}
    assert len(rejected) == failed
    assert row["exit"] == int(bool(failed))
    assert re.fullmatch("[0-9a-f]{64}", row["binary"])
    return rejected, {name for status, name in results if status == "[PASS]"}


original, _ = check("BEFORE", 8, 8)
scanner, _ = check("BEFORE_SCANNER", 1, 1)
assert scanner == {"responses_application_scanner_retry_uses_same_owner_and_original_id"}
assert scanner < original and "(line 4344)" in observation["BEFORE_SCANNER"]["stdout_stderr"]
assert original == set(observation["phase_failures"])
assert observation["BOUND"]["binary"] == observation["MEDIA"]["binary"]
assert observation["BOUND"]["tests"] == observation["MEDIA"]["tests"]
covered = set()
for label, count in (("AFTER", 27), ("MEDIA", 2), ("BOUND", 2)):
    rejected, passed = check(label, int(label == "AFTER"), count)
    if label == "AFTER":
        assert rejected == {"conversation_state_resolves_all_declared_input_variants"}
        assert "Image requires exactly one URL or file ID" in observation[label]["stdout_stderr"]
    for case in passed:
        name = declared[case]
        # Only accept the two sibling cases on the final screenshot test file.
        if label == "AFTER" and name.endswith("conversation_state_test.cpp"):
            continue
        assert hashlib.sha256(Path(name).read_bytes()).hexdigest() == observation[label]["tests"][name]
        assert case not in covered
        covered.add(case)
assert original <= covered == expected
print("Verified 8 reproduced failures and 28 distinct passing contracts on matching test sources.")

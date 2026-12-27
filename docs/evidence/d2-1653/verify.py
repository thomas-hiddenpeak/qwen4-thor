"""Offline verification only. Never starts an engine, worker or GPU."""
import csv
import hashlib
import json
from pathlib import Path
import struct

root = Path(__file__).resolve().parent
history = root.parent / "hkv-1653"
record = (root / "host.txt").read_text().splitlines()
assert record[-1] == "17 tests, 17 passed, 0 failed, 0 skipped"
assert len({line for line in record if line.startswith("[PASS]")}) == 17
assert "quota entries=49152 metadata_extra_B=1835008 ref_B=16" in record
assert ("mmap resident_cumulative=2359296 unmapped=2359296 "
        "peak_payload=1572864 live=0 drains=2") in record
for mode in (0, 1):
    assert (f"cache incremental={mode} rows=33 layers=12 restored=811008 "
            "second_copy=24576 pending=7 actual_next=9") in record
for row in json.loads((history / "rows.json").read_text()):
    groups, _, count, last = row["header"]
    order = [4 * g + i for g in row["ordered_group_ids"] for i in range(4)]
    order.extend(range(4 * groups, last + 1))
    assert len(order) == count and all(0 <= p <= last for p in order)
    packed = struct.pack(f"<{count}i", *order)
    assert hashlib.sha256(packed).hexdigest() == row["selection_sha256"]
    pages = len({p // 16 for p in order})
    assert (f"qsa last={last} count={count} pages={pages} "
            f"fixture_bytes={count * 2048}") in record
lines = [s.split(",", 1)[1] for s in record if s.startswith(("columns,", "ledger,"))]
assert lines == (root / "ledger.csv").read_text().splitlines()
data = {(r["group"], r["scenario"], int(r["share"])): r
        for r in csv.DictReader(lines)}
baseline = {(r["group"], r["case"], r["phase"]): r for r in
            csv.DictReader((history / "d2.csv").read_text().splitlines())}
cases = json.loads((history / "raw/http.json").read_text())["mixed"]
assert len(data) == len(lines) - 1 == len(baseline) == len(cases) * 2 == 16
bundle = 16 * 12 * 2048


def payload(tokens):
    return ((tokens + 15) // 16) * bundle


for case in cases:
    key = case["group"], case["scenario"]
    counts = [a + b for a, b in zip(case["inputs"], case["outputs"], strict=True)]
    parent = payload(counts[0])
    children = sum(map(payload, counts[1:]))
    reserved = sum(payload(n + 4) for n in counts[1:])
    prefix = case["cached"][1]
    assert case["cached"] == [0, prefix, prefix, prefix] and prefix % 16 == 0
    for share in (0, 1):
        row = data[*key, share]
        live = children - share * 2 * payload(prefix)
        assert int(row["fixed_B"]) == payload(208896 + 3 * 65536)
        assert int(row["parent_B"]) == parent
        assert int(row["logical_children_B"]) == children
        assert int(row["unique_children_B"]) == live
        assert int(row["reserved_children_B"]) == reserved
        assert int(row["transaction_peak_B"]) == max(parent, live)
        assert int(row["released_cumulative_B"]) == parent + live
        if share:
            for stage, size in (("parent", parent), ("children", live)):
                assert size == int(baseline[*key, stage]["after_D2_target_B"])
assert "single_full_model fixed_B=6442450944 peak_B=6442450944 saved_B=0" in record
log = (root / "compile.txt").read_text().splitlines()
assert len(set(line for line in log if line.startswith("compile "))) == 10
assert len(set(line for line in log if line.startswith("syntax "))) == 6
assert log[-1] == "compiled"
device = json.loads((root / "thor.json").read_text())
assert device["model_loads"] == 0 and not device["gpu_inference"] and not device["http_e2e"]
print("D2 host evidence OK, 17 tests, 2 ordered rows, 16 ledger rows, GPU/HTTP untested")

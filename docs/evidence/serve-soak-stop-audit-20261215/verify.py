"""Replay the disclosed shutdown fields without accessing a service or a lease."""
from collections import Counter
from copy import deepcopy
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT))
from tools.serve_soak import native_report as report


def verify():
    before = report.read(HERE / "before.json")
    after = report.read(HERE / "after.json")
    assert before["probe_source"] != after["probe_source"]
    assert before["altered"].keys() == after["altered"].keys()
    assert len(before["altered"]) == 21 and set(before["altered"].values()) == {"accepted"}
    assert Counter(after["altered"].values()) == {
        "durable supervisor cleanup missing": 3,
        "observation belongs to another service": 1,
        "required native soak records missing from seal": 1,
        "shutdown service identity differs": 3,
        "stop addressed another supervisor": 2,
        "stopped ledger differs from the ready generation": 5,
        "supervised stop was not requested": 6,
    }
    for item in (before, after):
        assert item["control_restored"] and item["model_starts"] == item["hours_run"] == 0
    initial = report.read(HERE / "before-inventory.json")
    current = report.read(HERE / "inventory.json")
    assert not initial["inventory_current"] and current["inventory_current"]
    assert len(initial["errors"]) == 1 and not current["errors"]
    assert current["mutation_checks"] == 41
    for key in ("fields", "completion_fields", "routes", "native_routes", "reviewed_source_anchors"):
        assert initial[key] == current[key]
    previous = report.read(HERE.parent / "serve-soak-business-audit-20261215/audit.json")
    runs = after["runs"]
    assert len(runs) == 5 and [r["original"] for r in runs] == previous["original"]
    assert sum(r["original"]["business_requests"] for r in runs) == 87
    for row in runs:
        assert row["plan"] == row["original"]["plan_sha256"]
        assert row["original"]["new_model_actions"] == 0
        values = row["redacted"]
        assert not values["stop"]["stop_durable"]
        report.verify_shutdown(**values)
        for name, fields in (("stop", dict(outer_pid=0)),
                             ("launcher", dict(stop_durable=False)),
                             ("launcher", dict(tree_cleanup_verified=1)),
                             ("ledger", dict(active={})),
                             ("ledger", dict(service_id="other")),
                             ("ledger", dict(generations=dict(model=True)))):
            changed = deepcopy(values)
            changed[name].update(fields)
            try:
                report.verify_shutdown(**changed)
            except ValueError:
                continue
            raise AssertionError((name, fields))
    for label, count in (("observations", 11), ("soak", 33)):
        text = (HERE / ("test_native_" + label + ".log")).read_text()
        assert f"Ran {count} tests" in text and text.rstrip().endswith("OK")
    print("Five preserved runs, 21 rejected shutdown variants and 44 targeted checks.")


if __name__ == "__main__":
    verify()

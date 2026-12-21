"""Read-only check of the six missing deployment groups against the rev794 inventory."""
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT))
from tools.ci import release_conditions, release_evidence, serve_handoff

BASE = "c23bf9903b251d58f54afe4fc89ad4fe44ab6368"
RUNTIME = "9d895dd79f1b03821ebcbd4745f3c8f616abc36c"
EARLY = {
    "file_list_memory": 807,
    "responses_item_errors": 827,
    "gateway_write_headers": 831,
}
LATER = {
    "responses_mcp_followup": 1089,
    "native_computer_actions": 1166,
    "native_search_python_selection": 1175,
}


def inventory():
    repo = release_evidence.Snapshot(ROOT)
    old = repo.read(BASE, release_evidence.GOALS)
    original = old["execution_queue"]
    previous = repo.read(BASE, "docs/" + original["registration"])
    assert previous["runtime_source"] == RUNTIME
    assert previous["publication"]["publication_revision"] == 794
    active = release_conditions.active_conditions(ROOT, previous)
    groups = original["conditional_deployment_blockers"]
    assert len(groups) == 25 and len(active) == 31 and active[:25] == groups
    assert len({frozenset(release_evidence.receipts(row)) for row in active}) == 31
    assert len(set(release_evidence.receipts(active))) == 50
    sources = original["bounded_next"]["verified_independent"]
    assigned = {}
    for key in (*EARLY, *LATER):
        detail = sources[key]
        relative = detail.get("receipt") or detail["verification"]
        path = "docs/" + relative
        proof = repo.read(BASE, path)
        assert proof["level"] == detail["level"] == 2
        assert (ROOT / path).read_bytes() == repo.git("show", BASE + ":" + path)
        group, = [g for g in active[25:] if set(release_evidence.receipts(g)) == {path}]
        assert group["package_status"] == "source_qualified_not_in_registered_pair"
        assert group["remaining"] and group["condition"]
        if key in LATER:
            assert detail["issue"] == LATER[key]
            assert group["source_cases"] == {str(LATER[key]): relative}
            assigned[path] = dict(issue=LATER[key])
        else:
            assert "source_cases" not in group
            assigned[path] = dict(pr=EARLY[key])
    assert len(assigned) == 6
    counts = serve_handoff.deployment_counts(active, has_mapping=True)
    assert counts["by_status"]["source_qualified_not_in_registered_pair"] == 30
    assert counts["by_status"]["observed_on_installed_pair"] == 1
    assert counts["source_mapping"] == dict(conditions=15, other_conditions=16, issues=27, receipts=26)
    return assigned, counts


def verify():
    assigned, counts = inventory()
    saved = json.loads((HERE / "summary.json").read_bytes())
    assert saved["runtime"] == RUNTIME and saved["previous"] == BASE
    assert saved["assigned"] == assigned and saved["counts"] == counts
    triage = saved["other"]
    assert len(triage["previous_release"]) == 3 and len(triage["sdk_and_examples"]) == 13
    other = set(triage["previous_release"] + triage["sdk_and_examples"])
    assert len(other) == 16 and not other.intersection(assigned)
    if sys.argv[1:] == ["--history"]:
        report = release_evidence.review(ROOT, BASE, since_commit=RUNTIME, discover_receipts=True)
        found = release_evidence.impact(report)["ungrouped_l2_receipts"]
        assert len(report["receipts"]) == 224
        assert sum(v["level"] == 2 for v in report["receipts"].values()) == 64
        assert set(found) == other | set(assigned)
        assert all(report["receipts"][path]["changed_inputs"] for path in assigned)
    else:
        assert len(sys.argv) == 1
    print("25 original groups and 6 additions checked, 50 unique receipts, 16 separate reviews")
    print(serve_handoff.deployment_summary(dict(deployment_counts=counts)))


if __name__ == "__main__":
    verify()

"""Check sanitized skill reader, isolated worker and Thor results for #1533."""
import json
from pathlib import Path


def read(name):
    return json.loads(Path(__file__).with_name(name).read_bytes())


def lease(row, failed=False):
    assert row["status"] == ("COMMAND_FAILED" if failed else "COMPLETED")
    assert row["child_returncode"] == int(failed)
    assert row["released"] and row["compute_backend"] == "nvml"
    assert row["lease_inherited_by_child"] and not row["performance_acceptance"]
    monitor = row["nvml_session"]
    assert monitor["worker_reaped"] and monitor["worker_returncode"] == 0
    assert monitor["status"] == "OK"
    assert monitor["queries"] == monitor["completed_queries"] > 0

def business(row):
    assert row["state"] == row["desired"] == "STOPPED"
    assert row["exit_code"] == 0 and row["stop_durable"] and row["cleanup_confirmed"]
    assert row["roles_exited"] and row["port_closed"] and row["duplicate_refused"]
    assert row["generations"] == {"controller": 1, "model": 1}
    assert not any(row["python_mapped"].values())
    assets = row["finalized"]
    assert assets["status"] == "PASS" and assets["finalized"]
    assert assets["allocated"] == assets["consumed"] == assets["freed"] == 1606
    assert assets["handed_live"] == assets["release_unknown"] == 0
    quota = row["server_destroyed"]
    assert not quota["poisoned"] and quota["entries"] == 0
    for label in ("charged", "live", "pending", "unknown"):
        assert quota[label + "_bytes"] == 0
    return [(r["name"], r["code"]) for r in row["requests"]]


checks = read("checks.json")
assert len(set(checks["host"])) == 13
assert checks["summary"] == "13 tests, 13 passed, 0 failed, 0 skipped"
assert {"skill_manifest_preserves_text_tags_and_scalar_aliases_in_worker",
        "skill_manifest_rejects_non_strings_bad_aliases_and_extra_documents",
        "skill_directory_zip_roundtrip_validates_folded_yaml_and_exact_file_bytes"
        } <= set(checks["host"])
assert set(checks["strict"]) == {
    f"-- Native {name} direct ELF dependency check passed"
    for name in ("engine", "guardian", "ingress")}
assert checks["inventory"]["inventory_current"] and not checks["inventory"]["errors"]
assert not checks["build_tool_matches"] and not checks["python_or_rust_shim_called"]
assert "libyaml" in checks["absent"] and checks["commands"] > 0
diff = read("comparison.json")
assert checks["base"] == diff["reference"]
assert diff["first"]["different"] == 173
assert diff["final"]["different"] == 0
for sample in ("first", "final"):
    row = diff[sample]
    assert sum(v.get("accepted", 0) + v.get("rejected", 0)
               for v in row["sets"].values()) == row["total"] == 32342
    assert sum(v.get("different", 0) for v in row["sets"].values()) == row["different"]
    assert len(bytes.fromhex(row["digest"])) == 32

review = diff["review"]
assert review["before"]["different"] == 301
assert review["before"]["total"] == review["after"]["total"] == 1229
assert review["tabs"]["total"] == 270
assert review["after"]["different"] == review["tabs"]["different"] == 0
assert review["siblings"]["total"] == 1152
assert review["siblings"]["prior"] == 292 and not review["siblings"]["different"]
assert checks["http_source"] == "b416cfd2bd8a762b04a21244d9d5051669b2a0ee"
assert checks["binaries"]["q4t"] != checks["http_binaries"]["q4t"]
initial = read("pre_review.json")
lease(initial["lease"])
assert business(initial["observation"])[-1] == ("plain", 200)
assert initial["observation"]["passed"] and initial["observation"]["plain"] == "42"
first = read("interrupted.json")
lease(first["lease"], failed=True)
assert business(first["observation"]) == [("ready", 200), ("config", 200)]
lease(read("lease.json"))
result = read("business.json")
assert first["observation"]["binary"] == initial["observation"]["binary"]
assert result["binary"] == checks["http_binaries"]["q4t"]
assert result["guardian"] == checks["http_binaries"]["q4t-guardian"]
assert business(result) == [
    ("ready", 200), ("config", 200), ("created", 200), ("read", 200),
    ("archive", 200), ("invalid", 400), ("duplicate", 400),
    ("preserved", 200), ("unchanged", 200),
    ("reimport", 200), ("delete", 200), ("absent", 404), ("plain", 200)]
for error in result["requests"][5:7]:
    assert error["error"]["code"] == "invalid_skill_manifest"
assert result["requests"][-2]["error"]["code"] == "object_not_found"
for a, b in ((3, 7), (4, 8)):
    assert result["requests"][a]["body_sha256"] == result["requests"][b]["body_sha256"]
assert result["description"] == "Review 发行记录。" and result["versions"] == ["1", "2"]
assert result["unchanged"] and result["passed"] and result["plain"] == "42"
print("Skill manifest comparison, worker, HTTP and cleanup verified")

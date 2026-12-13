"""Check the retained reader decisions and exact transition from the #537 writer."""
from hashlib import sha256
import gzip
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path[:0] = [str(HERE), str(ROOT), str(ROOT / "tools/examples")]
import replay
import tasks
from tools.project_tasks import engine, migration, store


def read(name):
    path = HERE / name
    raw = path.read_bytes()
    return json.loads(gzip.decompress(raw) if name.endswith(".gz") else raw)


def main():
    rows = replay.cases()
    record = read("contracts.json")
    originals = {k: sha256(v["wire"].encode()).hexdigest() for k, v in rows.items() if v["original"]}
    assert len(originals) == 9 and record["originals"] == originals
    expected = {k: "accepted" if v["valid"] else "rejected" for k, v in rows.items()}
    assert len(expected) == 51 and list(expected.values()).count("accepted") == 14
    assert replay.python(rows) == expected == record["expected"]
    clients = {"python", "node-6.34.0", "node-7.47.0"}
    assert set(record["baseline"]) == set(record["candidate"]) == clients
    before = record["baseline"]["python"]
    errors = [k for k in before if before[k] != expected[k]]
    assert len(errors) == 32 and all(expected[k] == "rejected" for k in errors)
    for client in clients:
        assert record["baseline"][client] == before
        assert record["candidate"][client] == expected
    changes = {"json-no-q4t_moderation_usage", "json-no-moderation", "sse-review-on-choice", "sse-extra-cost"}
    first, second = record["previous_schema"], record["candidate_schema"]
    assert first["checked"] == second["checked"] == 567
    assert set(first["passed"]) == set(second["passed"]) == set(expected)
    assert {k for k in expected if first["passed"][k] != second["passed"][k]} == changes
    assert not any(second["passed"][k] for k in changes)
    assert sum(not v for v in second["passed"].values()) == 19
    assert all(second["passed"][k] or expected[k] == "rejected" for k in expected)
    if sys.argv[1:] == ["--schema"]:
        import contracts
        assert contracts.check(ROOT / "docs") == second

    pairs = read("../serve-observer-mov-release-20261213/registration/packages.json")
    deployed = read("installed.json")
    assert set(deployed) == {"primary", "fallback"}
    for role, observed in deployed.items():
        package = pairs[role]
        assert observed["manifest"] == package["manifest_sha256"]
        assert len(observed["sources"]) == 3
        assert all(package["client_files"][k] == digest for k, digest in observed["sources"].items())
        assert set(observed["clients"]) == {"python", "node-7.47.0"}
        assert observed["falsely_accepted"] == errors

    host, saved = read("host.json"), read("tasks.json")
    assert host["new_model_starts"] == 0 and host["targeted_cases"] == 27
    version, = (item for item in json.loads((ROOT / migration.REGISTRY).read_bytes())["releases"]
                if item.get("source_commit") == host["prior_runtime"])
    assert version["archive_sha256"] == sha256((HERE / "source-history.tar.gz").read_bytes()).hexdigest()
    assert {t["reader_source"] for t in read("../serve-task-media-upgrade-20261214/tasks.json").values()
            } == {store.digest(version["runtime_sources"])}
    assert set(saved["upgrade"]["changed"]) == {k for k, v in engine.sources().items()
                                               if v != version["runtime_sources"][k]}
    assert tasks.read_turns() == saved["turns"]
    upgrade = saved["upgrade"]
    assert upgrade["verified_snapshot"] and upgrade["repeated_tool_reads"] == 0
    assert upgrade["source"] == host["prior_runtime"] and upgrade["altered_source"] == "runtime_unsupported"
    assert {r["before"] for r in upgrade["tasks"].values()} == {
        "COMPLETED", "TOOLS_PENDING", "REQUEST_UNKNOWN", "TOOL_UNKNOWN"}
    assert all(r["before"] == r["after"] for r in upgrade["tasks"].values())
    logs = read("logs.json.gz")
    assert "KeyError: 'logprobs'" in logs["units"] and logs["units"].count(" ... ok") == 20
    assert "No module named 'referencing'" in logs["selected-old"]
    assert "does not match" in logs["drift"]
    for key, count in (("recheck", 1), ("extra", 5), ("public", 1), ("selected-new", 9)):
        assert logs[key].count(" ... ok") == count and logs[key].endswith("OK\n")
    print("Verified 51 Chat cases per client, installed limitations, four prior turns and source upgrade.")


if __name__ == "__main__":
    main()

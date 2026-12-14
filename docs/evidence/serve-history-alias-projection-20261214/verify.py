"""Read original evidence offline. No sockets, hardware queries or inference."""
import base64
import gzip
from hashlib import sha256
import json
from pathlib import Path
import re
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path[:0] = [str(HERE), str(ROOT)]
import business
from recheck_issued import files
from tools.evalscope.nvml_process_query import verify_lease_samples
from tools.project_tasks import engine, migration, store

PAIR = HERE.parent / "serve-inference-contract-release-20261214"
TASKS = HERE.parent / "serve-task-pair-continuity-20261214/tasks.json"


def read(path):
    raw = path.read_bytes()
    return json.loads(gzip.decompress(raw) if path.suffix == ".gz" else raw)


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def source_id(mapping):
    return sha256("".join(f"{k}:{mapping[k]}\n" for k in sorted(mapping)).encode()).hexdigest()


def host():
    info = read(HERE / "host.json")
    checks = read(HERE / "native.json.gz")
    logs = checks["logs"]
    assert info["arch"] == "aarch64" and "Thor" in info["model"]
    roles = read(PAIR / "registration/packages.json")
    sources = read(HERE / "protocols.json.gz")
    assert set(roles) == {"primary", "fallback"}
    for role, pkg in roles.items():
        assert source_id(sources[role]) == pkg["protocol"]
        assert sources[role].keys() == sources["candidate"].keys()
    assert roles["primary"]["binary"] == info["release_engine"]
    assert source_id(sources["candidate"]) == info["protocol"]
    assert info["compared"] == len(sources["candidate"]) == 1152
    changed = set(info["changed"])
    assert len(changed) == 7
    for name in sources["primary"]:
        before = sources["primary"][name]
        assert (before != sources["candidate"][name]) == (name in changed)
        if name in changed:
            assert digest(ROOT / name) == sources["candidate"][name]
            assert sources["fallback"][name] == before
    assert "Duplicate test registration" in logs["duplicate-object"]
    assert "MergeInputSnapshots" in logs["unindexed-attempt"]
    assert "8 tests, 4 passed, 4 failed, 0 skipped" in logs["before-tests"]
    failed = set(re.findall(r"^\[FAIL\] (\w+)", logs["before-tests"], re.M))
    def passed(name, n):
        raw = logs[name]
        assert raw.endswith(f"{n} tests, {n} passed, 0 failed, 0 skipped\n")
        names = set(re.findall(r"^\[PASS\] (\w+)", raw, re.M))
        assert len(names) == n
        return names
    initial = passed("initial-tests", 35)
    final = passed("final-tests", 12)
    assert len(initial | final) == 37 and len(failed) == 4 and failed <= final
    assert "evals_interrupted_text_replays_once_with_original_input_and_seed" in final
    assert json.loads(logs["inventory"])["mutation_checks"] == 41
    assert "FAILED (failures=1)" in logs["client-before.py"]
    assert "not ok 1 - saved reasoning alias" in logs["client-before.node"]
    assert "Ran 4 tests" in logs["client-after.py"] and logs["client-after.py"].endswith("OK\n")
    for version in ("6.34.0", "7.47.0"):
        log = logs["client-after." + version]
        assert "# pass 3\n# fail 0" in log and "# skipped 0" in log
    readers = read(PAIR / "registration/packaged-readers.json")
    pins = {**readers["clients"], **readers["contracts"]}
    for name, raw in files().items():
        assert pins[name] == sha256(raw).hexdigest() != info["source_files"][name]
        assert info["source_files"][name] == digest(ROOT / name)
    assert set(checks["cross"]) == {"rev782-to-candidate", "candidate-to-rev782"}
    for name, case in checks["cross"].items():
        assert len(case["logs"]) == 2 and all("1 tests, 1 passed, 0 failed, 0 skipped" in s for s in case["logs"])
        data = case["records"]
        assert data["producer"] == data["consumer"]
        before = data["producer"]["frozen_response_parts"]
        after = data["aligned"]["frozen_response_parts"]
        assert sorted(r["index"] for r in before) == ([3, 5] if name.startswith("rev782") else [4, 7])
        assert sorted(r["index"] for r in after) == [4, 7]
        assert [r["binding"] for r in before] == [r["binding"] for r in after]
        assert len({r["binding"]["binding_sha256"] for r in after}) == 1
        for entry in after:
            original = "chatcmpl_alias:" + ("3" if entry["index"] == 4 else "5")
            assert entry["binding"]["item_id"] == "chatmsg_" + sha256(original.encode()).hexdigest()
        items = data["request"]["input"]
        assert len(items) == 8
        assert [i["content"][0]["text"] for i in items if i.get("type") == "reasoning"] == ["marker_one", "marker_two"]
        assert [items[k]["content"][0]["file_id"] for k in (4, 7)] == ["file_shared"] * 2
    prior = read(HERE / "upgrade.json")
    assert {r["reader_source"] for r in read(TASKS).values()} == {prior["source_digest"]}
    row, = [r for r in read(ROOT / migration.REGISTRY)["releases"] if r.get("source_commit") == prior["commit"]]
    assert row["archive_sha256"] == prior["archive_sha256"] == digest(HERE / "source-history.tar.gz")
    assert store.digest(row["runtime_sources"]) == prior["source_digest"]
    assert store.digest(engine.sources()) == prior["reader_digest"]
    assert sorted(k for k, v in engine.sources().items() if row["runtime_sources"][k] != v) == prior["affected"]
    verified = prior["checked"]
    assert verified["verified_snapshot"] and not verified["repeated_tool_reads"]
    assert verified["explicit_known_result_model_calls"] == 1 and verified["altered_source"] == "runtime_unsupported"
    assert {v["before"] for v in verified["tasks"].values()} == {"REQUEST_UNKNOWN","TOOL_UNKNOWN","COMPLETED","TOOLS_PENDING"}
    assert all(v["before"] == v["after"] for v in verified["tasks"].values())
    print("Verified 37 distinct contracts, two real host file round trips, four prior task states and both clients.")


def verify_device():
    info = read(HERE / "host.json")
    issue = read(PAIR / "issued.json")["publication"]
    lease = read(HERE / "lease.json")
    recorded = read(HERE / "http.json.gz")
    samples = recorded["samples"]
    verify_lease_samples(lease, samples)
    assert lease["status"] == "COMPLETED" and lease["child_returncode"] == 0 and lease["lease_inherited_by_child"]
    result = read(HERE / "device.json")
    assert result["status"] == "PASS" and result["starts"] == 1
    assert result["registered_revision"] == issue["publication_revision"] == 782
    assert result["manifest"] == issue["primary"] and result["registered_engine"] == issue["engine"]
    assert result["engine"] == info["program"] != issue["engine"]
    assert result["protocol"] == info["protocol"] and result["ports_free"] and result["model_exit"] == 0
    assert result["protected_unchanged"] and len(result["protected"]) == issue["protected_files"] == 13
    assert not samples[0]["pids"] and not samples[-1]["pids"]
    assert {p for sample in samples for p in sample["pids"]} == {result["pid"]}
    events = recorded["exchanges"]
    assert len(events) == result["business"]["requests"] <= business.MAX_REQUESTS
    iterator = iter(events)
    def exchange(name, path, value=None, *, tenant="alpha", status=(200,), method=None):
        row = next(iterator)
        method = method or ("GET" if value is None else "POST")
        assert (name, path, tenant, method) == (row["name"], row["path"], row["tenant"], row["method"])
        request = business.encode(value)[0]
        assert row["request"] == (base64.b64encode(request).decode() if request is not None else None)
        assert row["status"] in status
        raw = base64.b64decode(row["response"], validate=True)
        assert sha256(raw).hexdigest() == row["wire_sha256"]
        return json.loads(raw) if raw else None
    run = result["business"]
    assert business.review(exchange,run["model"]) == run["moderation"]
    assert business.replay(exchange,run["model"],ROOT,False) == run["replay"]
    assert next(iterator,None) is None
    print("Verified", len(events), "original TLS exchanges, usage control, real stored replay and cleanup.")


if __name__ == "__main__":
    host()
    if sys.argv[1:] != ["--host"]:
        verify_device()

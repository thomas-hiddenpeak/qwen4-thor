"""Reconstruct the four protocol identities from rev768 evidence and the frozen patch."""
from copy import deepcopy
import gzip
import hashlib
import json
from pathlib import Path
import re


HERE = Path(__file__).resolve().parent
REGISTERED = HERE.parent / "serve-container-count-release-20261212"


def read(path):
    return json.loads(path.read_bytes())


def identity(sources):
    lines = "".join(f"{name}:{sources[name]}\n" for name in sorted(sources))
    return hashlib.sha256(lines.encode()).hexdigest()


def check(row, baseline):
    issued = read(REGISTERED / "issued.json")["publication"]
    direct = HERE.parent / "serve-direct-python-terminal-20261212"
    source = read(direct / "source.json")
    acquired = read(direct / "execution.json")
    reader = read(HERE.parent / "serve-program-python-sdk-20261212/node-types/node.json")
    assert row["revision"] == issued["publication_revision"] == 768
    assert row["frozen"] == "602e11252888f69051127ad7383bc4de849f47f7"
    assert len(baseline) == row["protocol_inputs_per_role"] == source["inputs"]
    retained = row["retained"]
    assert set(retained) == {"src/server/eval_model_grading.cpp", "src/server/eval_model_grading.h", "src/server/eval_runs.cpp"}
    primary, fallback = (row["roles"][r] for r in ("primary", "fallback"))
    assert primary["source"] != fallback["source"] and primary["tree"] != fallback["tree"]
    assert primary["changes"] == fallback["changes"] and len(primary["changes"]) == 17
    assert primary["reader"] == fallback["reader"] and not (set(retained) & primary["changes"].keys())
    for role, snapshot in row["roles"].items():
        material = read(REGISTERED / (role + "-material.json"))
        comp = snapshot["comparison"]
        assert snapshot["parent"] == material["source"] != snapshot["source"]
        assert re.fullmatch("[0-9a-f]{40}", snapshot["source"]) and re.fullmatch("[0-9a-f]{64}", snapshot["bundle_sha256"])
        assert comp["role"] == role and comp["manifest"] == issued[role] and comp["registered_engine"] == material["engine"]
        assert comp["candidate_engine"] is None and comp["program_identity"] == "changed"
        assert set(comp["registered_capacity_records"]) == {"primary", "light"}
        assert len(comp["schemas"]) == 11 and all(
            not s["changed"] and s["registered"] == s["candidate"] for s in comp["schemas"].values())
        before = dict(baseline)
        for path, (old_primary, old_fallback) in retained.items():
            assert before[path] == old_primary != old_fallback
            if role == "fallback":
                before[path] = old_fallback
        assert identity(before) == material["protocol"] == comp["registered_protocol"]
        after = dict(before)
        for path, (old, new) in snapshot["changes"].items():
            assert after[path] == old != new
            after[path] = new
        assert identity(after) == comp["candidate_protocol"] != comp["registered_protocol"]
        if role == "primary":
            assert identity(after) == acquired["protocol"]
            for name, change in source["changed_protocol_inputs"].items():
                assert after[name] == change["candidate"]
        client = snapshot["reader"]
        assert client["path"] == "tools/serve_responses/stream_client.d.mts"
        assert client["issued"] != client["frozen"] == reader["declaration_sha256"]


def main():
    scope = read(HERE / "scope.json")
    baseline = json.loads(gzip.decompress((HERE / "baseline-inputs.json.gz").read_bytes()))
    check(scope, baseline)
    for mutate in ("same_candidate", "stale_reader"):
        wrong = deepcopy(scope)
        primary, fallback = (wrong["roles"][r] for r in ("primary", "fallback"))
        if mutate == "same_candidate":
            fallback["comparison"]["candidate_protocol"] = primary["comparison"]["candidate_protocol"]
        else:
            for item in (primary, fallback):
                item["reader"]["frozen"] = item["reader"]["issued"]
        try:
            check(wrong, baseline)
        except AssertionError:
            continue
        raise ValueError(f"Unexpectedly accepted {mutate}")
    print("Two independent sources, four exact protocol identities and two negative controls verified.")


if __name__ == "__main__":
    main()

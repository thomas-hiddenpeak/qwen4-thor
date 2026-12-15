"""Offline audit of the rev786 successor pair, before stopped registration."""
from hashlib import sha256
import json
from pathlib import Path
import runpy
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
REG = HERE / "registration"
PREVIOUS = HERE.parent / "serve-reader-provider-release-20261215"
POLICY = HERE.parent / "serve-host-policy-handoff-20261215"
GUARDIAN = HERE.parent / "serve-host-runtime-admission-20261215"


def read(path):
    return json.loads(path.read_bytes())


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def check():
    freeze = read(HERE / "freeze.json")
    src = freeze["source_commit"]
    pr = read(REG / "source-review.json")
    assert pr["baseRefName"] == "main" and pr["state"] == "MERGED"
    assert pr["mergeCommit"]["oid"] == src and pr["number"] == 657
    assert any(row.get("name") == "host-contracts" and row["conclusion"] == "SUCCESS"
               for row in pr["statusCheckRollup"])
    assert freeze["limits"] == dict(model_starts=2, model_requests=4, service_http=8,
                                    managed_seconds=900, cold_start=False, reboot=False, soak=False)
    policy = read(POLICY / "change-validation.json")
    for name, pin in policy["inputs"].items():
        assert digest(ROOT / name) == pin, name
    runpy.run_path(str(POLICY / "verify.py"))["main"]()
    guardian = read(GUARDIAN / "guardian.json")
    linked = read(GUARDIAN / "change-validation.json")["inputs"]
    sources = read(HERE / "native-sources.json")
    assert len(sources) == 86 and len(set(guardian["inputs"])) == 20
    for name in guardian["inputs"]:
        assert sources[name] == linked[name] == digest(ROOT / name)
    for name, pin in sources.items():
        assert digest(ROOT / name) == pin
    assert digest(GUARDIAN / "guardian.json") == freeze["guardian_source"]
    assert guardian["candidate"] == freeze["guardian"] != guardian["installed_pair_guardian"]
    report = read(REG / "operator-surface.json")
    assert report["native_source"] == src and report["native_source_files"] == len(sources)
    pair = read(REG / "packages.json")
    for role, package in pair.items():
        assert package["native_build_sha256"] == report["native_receipts"][role]
        assert package["manifest_sha256"] == report["roles"][role]["manifest"]
        assert package["profile_sha256"] == freeze["roles"][role]["profiles"]
        assert package["parent"] == freeze["roles"][role]["manifest"]
        for name, pin in package["service_sources"].items():
            if name in policy["inputs"]:
                assert pin == policy["inputs"][name]
    prior = read(PREVIOUS / "issued.json")
    task = read(REG / "task-review.json")
    assert task["previous_business"] == prior["project_task_review"]
    assert task["unchanged_roles"] and task["verified_reuse"] and task["new_grants"] == 0
    assert task["preflight_sha256"] == digest(REG / "task-preflight.json")
    assert task["reads"] == task["chat_requests"] == task["model_starts"] == 0
    binding = read(REG / "binding-review.json")
    assert binding["target"] == pair["primary"]["manifest_sha256"]
    assert binding["prior"] == prior["publication"]["primary"] and not binding["engine_changed"]
    assert binding["maintenance_manager"] == binding["publication_manager"]
    assert len(binding["distributed_changes"]) == 9
    runpy.run_path(str(REG / "verify.py"))["managed"]()
    sources = read(REG / "operator-sources.json")
    runpy.run_path(str(REG / "operator_sources.py"))["verify"](sources)
    assert sources["source"] == src
    print("Reviewed source, independent rollback, Guardian inputs and operator checks verified.")


if __name__ == "__main__":
    assert len(sys.argv) == 1
    check()

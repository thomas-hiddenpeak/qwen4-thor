"""Offline cross-check against the four sealed identities and prior decision."""
import hashlib
import json
from pathlib import Path


HERE = Path(__file__).resolve().parent
OLD = HERE.parent / "serve-reader-provider-release-20261215"
NEW = HERE.parent / "serve-guardian-readers-20261215"


def read(path):
    return json.loads(path.read_bytes())


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def check():
    data = read(HERE / "compared.json")
    original = read(OLD / "issued.json")
    plan = read(NEW / "registration/distribution-plan.json")
    assert data["previous_revision"] == original["publication"]["publication_revision"] == 786
    assert data["previous_sha256"] == digest(OLD / "issued.json")
    assert data["candidate_sha256"] == digest(NEW / "registration/packages.json")
    assert data["capacity_inputs_matched"] and data["service_acceptance_required"]
    assert data["model_starts"] == 0 and set(data["roles"]) == {"primary", "fallback"}
    for role, report in data["roles"].items():
        prior, candidate = [read(p / "registration/packages.json")[role] for p in (OLD, NEW)]
        assert report["previous"] == prior["manifest_sha256"] == candidate["parent"]
        assert report["candidate"] == candidate["manifest_sha256"] != report["previous"]
        for key, field in (("profiles", "profile_sha256"), ("protocol", "protocol"),
                           ("engine", "binary"), ("qualification", "capacity_qualification")):
            assert report[key] == prior[field] == candidate[field]
        assert report["qualification"] == digest(OLD / (role + "-verification.json"))
        assert report["profiles"] == read(OLD / (role + "-verification.json"))["profile_hashes"]
        assert report["changed_native"] == ["src/service/guardian_main.cpp"]
        service = set(report["changed_service"])
        assert {"native-build.json", "bin/q4t-guardian"} <= service
        distributed = {k for k in service if k.startswith("source/")}
        distributed.update("engine/clients/" + k for k in report["changed_clients"])
        assert distributed == set(plan["roles"][role]["changes"]) and len(distributed) == 9
    log = (HERE / "unit.log").read_text()
    assert log.count(" ... ok") == 6 and "Ran 6 tests" in log and log.rstrip().endswith("OK")
    print("Both engines and all four capacity receipts match. Service acceptance remains separate.")


if __name__ == "__main__":
    check()

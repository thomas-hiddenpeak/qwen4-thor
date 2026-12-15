"""Read-only witness of the stopped handoff guard during predecessor retention."""
import gzip
import hashlib
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
PREVIOUS = HERE.parent / "serve-reader-provider-release-20261215/issued.json"
sys.path.insert(0, str(ROOT))
from tools.serve_audit.refresh_release_handoff import verify_registration


def read(path):
    return json.loads(path.read_bytes())


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def capture(build):
    expected = read(PREVIOUS)["publication"]
    state = build / "service-native-state"
    files = ("service-publication/policy.json", "version-selection/policy.json",
             "profile-selection/policy.json", "ledger.json", "service.json")
    before = {name: digest(state / name) for name in files}
    verify_registration(build, expected, stopped_handoff=True)
    refused = []
    for field in ("version_revision", "profile_revision"):
        try:
            verify_registration(build, {**expected, field: expected[field] - 1}, stopped_handoff=True)
        except ValueError as exc:
            assert str(exc) == "Stale handoff revision for " + field
            refused.append(field)
        else:
            raise AssertionError("A stale receipt was accepted")
    live = read(state / "ledger.json")["state"]
    assert before == {name: digest(state / name) for name in files}
    return dict(installed=expected, desired=live["desired"], active=live["active"],
                refused=refused, predecessor=digest(PREVIOUS), stable=before, model_actions=0)


def check(result):
    assert result["predecessor"] == digest(PREVIOUS)
    assert result["installed"] == read(PREVIOUS)["publication"]
    assert result["refused"] == ["version_revision", "profile_revision"]
    assert result["desired"] == "STOPPED"
    assert result["active"] == dict(controller=None, model=None, gateway=None)
    assert result["model_actions"] == 0 and len(result["stable"]) == 5
    assert "FAILED (failures=27)" in gzip.decompress((HERE / "before.log.gz").read_bytes()).decode()
    suites = dict(refresh_release_handoff=9, release_handoff=8, operator_handoff=8, bind_publication_release=3)
    for name, count in suites.items():
        raw = (HERE / (name + ".log")).read_text()
        assert f"Ran {count} tests" in raw and raw.rstrip().endswith("OK")
        assert raw.count(" ... ok") == count
    print("Verified the stopped rev786 handoff, stale revision refusals and 28 affected checks.")


if __name__ == "__main__":
    if sys.argv[1:]:
        action, location = sys.argv[1:]
        assert action == "--capture"
        result = capture(Path(location))
        check(result)
        with (HERE / "observed.json").open("x") as out:
            json.dump(result, out, indent=2)
            out.write("\n")
    else:
        check(read(HERE / "observed.json"))

"""Reproduce the exact pre-registration checks using their merged Git tree."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tarfile
import tempfile

ROOT = Path(__file__).resolve().parents[4]
QUALIFIED = "29a10b26548093afb9c350fc7ac69af5040b5d9e"
HANDOFF = "7446c271f310fdc479d3b57c627f1dd7270a5be5"
PHASE = "docs/evidence/serve-guardian-readers-20261215"
POLICY = "docs/evidence/serve-host-policy-handoff-20261215"
INVENTORY = "tools/serve_audit/inventory.json"


def git(*args):
    return subprocess.check_output(["git", *args], cwd=ROOT)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def load(commit, path):
    return json.loads(git("show", commit + ":" + path))


def verify():
    # The release PR and the independent verifier change have different inputs.
    # Pin both trees. No current files are swapped or staged during verification.
    git("merge-base", "--is-ancestor", QUALIFIED, HANDOFF)
    receipt = "change-validation.json"
    phase = load(QUALIFIED, PHASE + "/" + receipt)
    policy = load(QUALIFIED, POLICY + "/" + receipt)
    previous = git("show", QUALIFIED + ":" + INVENTORY)
    current = git("show", HANDOFF + ":" + INVENTORY)
    assert digest(previous) == policy["inputs"][INVENTORY]
    old, new = json.loads(previous), json.loads(current)
    updates = {}
    for name in ("tools/serve_soak/native_report.py", "tools/serve_soak/native_observations.py"):
        before = digest(git("show", QUALIFIED + ":" + name))
        after = digest(git("show", HANDOFF + ":" + name))
        assert old["sources_sha256"][name] == before != after
        old["sources_sha256"][name] = after
        updates[name] = dict(before=before, after=after)
    assert old == new
    paths = {"CMakeLists.txt", "cmake", "include", "src", "tools", "tests", PHASE, POLICY,
             "docs/evidence/serve-reader-provider-release-20261215"}
    for row in (phase, policy):
        for name in row["inputs"]:
            if name.startswith("docs/"):
                paths.add(name)
    build = ROOT / "build"
    build.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=build) as work:
        target = Path(work)
        with subprocess.Popen(["git", "archive", QUALIFIED, "--", *sorted(paths)],
                              cwd=ROOT, stdout=subprocess.PIPE) as process:
            with tarfile.open(fileobj=process.stdout, mode="r|") as archived:
                archived.extractall(target, filter="data")
            assert process.wait() == 0
        for row in (phase, policy):
            for key in ("inputs", "artifacts"):
                for name, pin in row[key].items():
                    assert digest((target / name).read_bytes()) == pin, name
        log = subprocess.check_output([sys.executable, "-IB", phase["verify"]], cwd=target)
        assert b"Guardian inputs and operator checks verified." in log
    return dict(qualified=QUALIFIED, handoff=HANDOFF, original_verifier=phase["verify"],
                reply=log.decode().splitlines(), phase_inputs=len(phase["inputs"]),
                phase_artifacts=len(phase["artifacts"]), policy_inputs=len(policy["inputs"]),
                policy_artifacts=len(policy["artifacts"]), inventory_old=digest(previous),
                inventory_new=digest(current), inventory_updates=updates, model_starts=0)


if __name__ == "__main__":
    print(json.dumps(verify(), indent=2))

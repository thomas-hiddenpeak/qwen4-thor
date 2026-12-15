"""Compute both preparation source sets from the reviewed tree, including new service headers."""
from hashlib import sha256
import json
from pathlib import Path
import subprocess

COMMON = ("tools/serve_recovery", "tools/serve_service", "tools/serve_host",
          "tools/serve_ops", "tools/serve_gateway", "tools/evalscope", "tools/examples")
EXTRA = {
    "day": ("tools/serve_soak", "tools/serve_pressure", "tools/serve_backpressure"),
    "cold": ("src/service", "include/q4t/service"),
}
SPEECH = {"docs/evidence/serve-tts-sampling-20261205/capacities.json",
          "tools/native_tts/builtin_voice_prompts.py"}
DOCUMENT = "docs/SERVE_MEMORY_STOP_2026-11-03.md"


def read(path):
    return json.loads(Path(path).read_bytes())


def names(repository, commit, native):
    """Select inputs from Git objects before populating the operator checkout."""
    targets = {}
    for key, extra in EXTRA.items():
        raw = subprocess.check_output(["git", "ls-tree", "-rz", "--name-only",
                                       commit, "--", *COMMON, *extra], cwd=repository)
        targets[key] = {p.decode() for p in raw.split(b"\0") if p} | set(native) | {DOCUMENT}
    targets["day"].update(SPEECH)
    return targets


def capture(repository, native_receipt, operator, prior):
    native = read(native_receipt)["source_files"]
    checkout = Path(operator["day"]["workspace"])
    commit = operator["day"]["source_commit"]
    targets = names(repository, commit, native)
    pins = {}
    result = dict(source=commit, native_sources=len(native), entries={})
    for key, files in targets.items():
        row = operator[key]
        plan = read(row["plan"])
        previous = read(prior[key]["plan"])
        assert sha256(Path(row["plan"]).read_bytes()).hexdigest() == row["plan_sha256"]
        assert sha256(Path(prior[key]["plan"]).read_bytes()).hexdigest() == prior[key]["plan_sha256"]
        assert plan["source_commit"] == commit and plan["sources"].keys() == files
        assert previous["sources"].keys() <= files
        for name, pin in plan["sources"].items():
            assert pin == pins.setdefault(name, pin)
            path = checkout / name
            assert path.resolve(strict=True) == path
            assert sha256(path.read_bytes()).hexdigest() == pin
        result["entries"][key] = dict(count=len(files), plan=row["plan_sha256"],
                                      added=sorted(files - previous["sources"].keys()),
                                      checked=row["checked"], model_actions=row["model_actions"] if key == "cold" else row["model_starts"])
    assert all(pins[name] == pin for name, pin in native.items())
    result["source_count"] = len(pins)
    result["sources_sha256"] = sha256(json.dumps(pins, sort_keys=True).encode()).hexdigest()
    result["missing_from_previous_checkout"] = sorted(
        pins.keys() - set().union(*(read(prior[k]["plan"])["sources"] for k in targets))
        - {n for n in pins if n.startswith("tools/")})
    verify(result)
    return result


def verify(result):
    entries = result["entries"]
    assert set(entries) == {"day", "cold"}
    assert entries["day"]["count"] == 771 and entries["cold"]["count"] == 767
    assert all(row["checked"] and row["model_actions"] == 0 for row in entries.values())
    assert result["missing_from_previous_checkout"] == []
    additions = {"tools/serve_recovery/testdata/deployment-store-153aa795e.py.txt",
                 "tools/serve_recovery/testdata/archive_sources/"
                 "c098650497aecbf5806d6956bb858d07e27a349755fa959d40d707cfa285d09e.py.txt"}
    assert all(row["added"] == sorted(additions) for row in entries.values())
    assert result["native_sources"] == 86 and len(result["sources_sha256"]) == 64

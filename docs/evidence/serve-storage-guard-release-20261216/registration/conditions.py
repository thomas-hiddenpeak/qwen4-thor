"""Bind the complete deployment queue to candidate and predecessor manifests."""
import hashlib
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
PHASE = HERE.parent
ROOT = PHASE.parents[2]
CHAT = ("tools/examples/chat_client.py", "tools/examples/js/chat_client.mjs")
STREAM = tuple("tools/serve_responses/stream_client." + suffix for suffix in ("py", "mjs", "d.mts"))
CHECKS = (
    ("history", (), (), CHAT + STREAM, ()),
    ("storage", (), ("profile_live_reuse",), (),
     ("schemas/application.json", "schemas/message.json", "schemas/openapi.json")),
)


def read(path):
    return json.loads(path.read_bytes())


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def receipts(value):
    if isinstance(value, str) and value.endswith("/change-validation.json"):
        yield value if value.startswith("docs/") else "docs/" + value
    if isinstance(value, (list, dict)):
        for item in (value.values() if isinstance(value, dict) else value):
            yield from receipts(item)


def inspect():
    roles = read(HERE / "packages.json")
    scoped = read(HERE / "source-reuse.json")
    before = read(HERE / "condition-baseline.json")
    native = read(PHASE / "native.json")
    programs = read(PHASE / "programs.json")
    freeze = read(PHASE / "freeze.json")
    plan = read(HERE / "distribution-plan.json")
    assert freeze["groups"] == [item["condition"] for item in before]
    assert len(set(freeze["groups"])) == len(CHECKS) == 2
    pins = {k: v["sha256"] for k, v in freeze["receipts"].items()}
    assert pins == scoped["source_receipts"] and len(pins) == 18
    supplements = set(read(HERE / "condition-supplements.json"))
    assert len(supplements) == 3 and not supplements.intersection(receipts(before))
    assert set(receipts(before)) | supplements == pins.keys()
    assert all(digest(ROOT / n) == pin for n, pin in pins.items())
    assert digest(ROOT / freeze["workers"]["record"]) == freeze["workers"]["sha256"]
    results = []
    for old, (name, sources, managers, clients, schemas) in zip(before, CHECKS, strict=True):
        assert old["observed_on_revision"] == native["registered_revision"] == 790
        assert old["observed_packages"] == {role: pkg["parent"] for role, pkg in roles.items()}
        proofs = set(receipts(old))
        assert proofs and proofs <= freeze["receipts"].keys()
        service = ["tools/serve_recovery/" + n + ".py" for n in managers]
        native_files = freeze["native"] if name == "storage" else []
        if native_files:
            assert len(native_files) == 19
            assert set(native_files) == {n for n in freeze["changes"] if n.startswith(("src/", "include/"))}
            for file in native_files:
                assert digest(ROOT / file) == freeze["changes"][file]["after"]["sha256"]
        matches = {}
        for role, pkg in roles.items():
            build = programs[role]
            seal = read(HERE / ("distribution-" + role + ".json"))
            assert pkg["manifest_sha256"] == seal["manifest"] and pkg["binary"] == build["engine"]
            assert pkg["protocol"] == build["protocol"] == native["roles"][role]["protocol"]
            assert pkg["shell"]["source_manifest_sha256"] == build["source_inventory"]
            assert set(native_files) <= set(freeze["native"]) <= set(native["roles"][role]["changed_sources"])
            assert all(pkg["client_files"][n] == scoped["client_sources"][n] for n in clients)
            for path in service:
                assert pkg["service_sources"][path] == scoped["service_sources"][path]
                assert pkg["service_sources"][path] == plan["roles"][role]["files"]["source/" + path]
            live = seal["distribution"]["live_workers"]
            assert live["engine"] == build["engine"] and live["files"] == freeze["workers"]["files"]
            assert live["record_sha256"] == freeze["workers"]["sha256"]
            for path, comparison in build["preflight"]["schemas"].items():
                assert comparison["changed"] == (path in freeze["schemas"])
                assert (comparison["registered"] != comparison["candidate"]) == comparison["changed"]
                assert comparison["candidate"] == seal["schemas"][path]
            assert seal["distribution"]["client_commit"] == pkg["client_source"] == freeze["product_commit"]
            matches[role] = dict(manifest=pkg["manifest_sha256"], engine=pkg["binary"],
                                 protocol=pkg["protocol"], inputs=build["source_inventory"])
        results.append(dict(key=name, condition=old["condition"], receipts=sorted(proofs),
                            changed_native=native_files, service=service, clients=list(clients),
                            schemas=list(schemas), roles=matches))
    assert {n for c in results for n in c["service"]} == scoped["service_sources"].keys()
    assert {n for c in results for n in c["clients"]} == scoped["client_sources"].keys()
    return results


if __name__ == "__main__":
    assert inspect() == read(HERE / "conditions.json")
    print("Verified two delivery conditions across both packages.")

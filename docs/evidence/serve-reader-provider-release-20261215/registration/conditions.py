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
    ("responses", (), (), STREAM[:2], ()),
    ("chat", (), (), CHAT, ()),
    ("providers", (), ("profile_live_reuse",), (), ()),
    ("host_entry", (), ("host_entry", "host_install", "device_domain"), (), ()),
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
    assert len(set(freeze["groups"])) == len(CHECKS) == 4
    assert freeze["receipts"] == scoped["source_receipts"] and len(freeze["receipts"]) == 13
    assert len(set(receipts(before))) == 8
    assert all(digest(ROOT / n) == pin for n, pin in freeze["receipts"].items())
    assert digest(ROOT / freeze["workers"]["record"]) == freeze["workers"]["sha256"]
    results = []
    for old, (name, sources, managers, clients, schemas) in zip(before, CHECKS, strict=True):
        assert old["observed_on_revision"] == native["registered_revision"] == 784
        assert old["observed_packages"] == {role: pkg["parent"] for role, pkg in roles.items()}
        proofs = set(receipts(old))
        assert proofs and proofs <= freeze["receipts"].keys()
        service = ["tools/serve_recovery/" + n + ".py" for n in managers]
        native_files = freeze["native"] if name == "providers" else []
        if native_files:
            assert len(native_files) == 13
            assert all(n.startswith("src/server/mcp_provider") for n in native_files)
            for file in native_files:
                assert digest(ROOT / file) == freeze["changes"][file]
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
                assert not comparison["changed"]
                assert comparison["registered"] == comparison["candidate"] == seal["schemas"][path]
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
    print("Verified four delivery conditions across both packages.")

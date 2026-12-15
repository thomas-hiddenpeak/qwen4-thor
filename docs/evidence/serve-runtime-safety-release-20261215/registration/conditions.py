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
    ("history_aliases", ("reasoning_options.cpp", "input_contract.cpp"), (), (), ("message",)),
    ("chat_stream", (), (), CHAT[1:], ()),
    ("device_removal", (), ("cold_authority", "device_domain"), (), ()),
    ("host_policy", (), ("host_entry",), (), ()),
    ("chat_http", ("chat_http.cpp",), (), CHAT, ()),
    ("legacy_parallel", ("chat_capabilities.cpp", "legacy_tools.cpp"), ("profile_migration",), (), ("openapi",)),
    ("chat_selection", (), (), CHAT, ()),
    ("responses", (), (), STREAM, ()),
    ("recovery_hold", (), ("outer_runtime", "child"), (), ()),
    ("matroska", ("file_video_container.h", "file_video.cpp", "file_video_worker.cpp"),
     ("profile_migration", "profile_live_reuse"), (), ("openapi",)),
    ("pressure_recovery", (), ("profile_memory", "profile_controller", "controller"), (), ("config",)),
    ("live_admission", ("chat_realtime.cpp", "live_media_process.cpp", "sip_service.cpp"),
     ("resource_client", "resource_compat", "service"), (), ()),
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
    assert len(set(freeze["groups"])) == len(CHECKS) == 12
    assert freeze["receipts"] == scoped["source_receipts"] and len(freeze["receipts"]) == 72
    assert len(set(receipts(before))) == 65
    assert all(digest(ROOT / n) == pin for n, pin in freeze["receipts"].items())
    assert digest(ROOT / freeze["workers"]["record"]) == freeze["workers"]["sha256"]
    results = []
    for old, (name, sources, managers, clients, schemas) in zip(before, CHECKS, strict=True):
        assert old["observed_on_revision"] == native["registered_revision"] == 782
        assert old["observed_packages"] == {role: pkg["parent"] for role, pkg in roles.items()}
        proofs = set(receipts(old))
        assert proofs and proofs <= freeze["receipts"].keys()
        service = ["tools/serve_recovery/" + n + ".py" for n in managers]
        if name == "recovery_hold":
            service.append("tools/evalscope/gpu_exclusive.py")
        native_files = ["src/server/" + n for n in sources]
        if name == "live_admission":
            native_files.extend("src/service/" + n for n in (
                "ingress_main.cpp", "live_sip_main.cpp", "live_webrtc_main.cpp", "sip_media_main.cpp",
                "live_worker_limits.h"))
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
            for schema in schemas:
                path = "schemas/" + schema + ".json"
                comparison = build["preflight"]["schemas"][path]
                assert comparison["changed"] and comparison["registered"] != comparison["candidate"]
                assert comparison["candidate"] == seal["schemas"][path]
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
    print("Verified twelve delivery conditions across both packages.")

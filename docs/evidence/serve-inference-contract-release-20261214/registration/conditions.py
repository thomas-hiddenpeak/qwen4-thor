"""Bind the seven reviewed deployment conditions to the actual two signed packages."""
import hashlib
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
PHASE = HERE.parent
ROOT = PHASE.parents[2]
CHAT = ("tools/examples/chat_client.py", "tools/examples/js/chat_client.mjs")
STREAM = tuple("tools/serve_responses/stream_client." + suffix for suffix in ("py", "mjs", "d.mts"))
CHECKS = (
    ("transcribed_cache", ("chat_audio_inputs.cpp", "prompt_cache_policy.cpp"), (), ()),
    ("chat_history", (), CHAT, ()),
    ("preflight", ("chat_preflight.cpp", "chat_plan.cpp"), CHAT, ("application", "preflight")),
    ("model_identity", ("chat_capabilities.cpp", "model_catalog.cpp"), CHAT, ()),
    ("streamable_webm", ("file_video_container.h", "file_video.cpp", "file_video_worker.cpp"), (), ()),
    ("client_readback", (), CHAT + STREAM, ("openapi", "response")),
    ("function_results", ("responses_input.cpp", "responses_state.cpp", "responses_execution.cpp",
                          "tool_result_contracts.cpp", "conversation_state.cpp"), (), ("openapi",)),
)


def read(path):
    return json.loads(path.read_bytes())


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def inspect():
    roles = read(HERE / "packages.json")
    scoped = read(HERE / "source-reuse.json")
    before = read(HERE / "condition-baseline.json")
    native = read(PHASE / "native.json")
    programs = read(PHASE / "programs.json")
    results = []
    assert len(before) == len(CHECKS) == 7
    assert len({item["condition"] for item in before}) == 7
    for old, (name, sources, clients, schemas) in zip(before, CHECKS, strict=True):
        assert old["observed_on_revision"] == native["registered_revision"] == 780
        assert old["observed_packages"] == {role: pkg["parent"] for role, pkg in roles.items()}
        receipts = {"docs/" + v for k, v in old.items() if k.endswith("source_qualified")}
        if name == "transcribed_cache":
            receipts.add("docs/evidence/serve-batch-audio-boundary-20261214/change-validation.json")
        assert receipts and all(scoped["source_receipts"][n] == digest(ROOT / n) for n in receipts)
        matches = {}
        for role, pkg in roles.items():
            build = programs[role]
            seal = read(HERE / ("distribution-" + role + ".json"))
            assert pkg["manifest_sha256"] == seal["manifest"] and pkg["binary"] == build["engine"]
            assert pkg["protocol"] == build["protocol"] == native["roles"][role]["protocol"]
            assert pkg["shell"]["source_manifest_sha256"] == build["source_inventory"]
            assert set("src/server/" + n for n in sources) <= set(native["roles"][role]["changed_sources"])
            assert all(pkg["client_files"][n] == scoped["client_sources"][n] for n in clients)
            for schema in schemas:
                path = "schemas/" + schema + ".json"
                comparison = build["preflight"]["schemas"][path]
                assert comparison["changed"] and comparison["registered"] != comparison["candidate"]
                assert comparison["candidate"] == seal["schemas"][path]
            matches[role] = dict(manifest=pkg["manifest_sha256"], engine=pkg["binary"],
                                 protocol=pkg["protocol"], inputs=build["source_inventory"])
        results.append(dict(key=name, condition=old["condition"], receipts=sorted(receipts),
                            changed_native=list(sources), clients=list(clients), schemas=list(schemas), roles=matches))
    return results


if __name__ == "__main__":
    assert inspect() == read(HERE / "conditions.json")
    print("All seven prebuilt delivery conditions match both sealed packages.")

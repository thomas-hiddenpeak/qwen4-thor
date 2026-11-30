"""Qualify the issued transcription request and delegated speech session on each production capacity."""
from pathlib import Path

from tools.serve_audit import realtime_transcription_handoff as handoff
from tools.serve_audit.sdk_business_evidence import Catalog
from tools.serve_recovery import profile_live_reuse as history, profile_record
from tools.serve_responses import environment_lifecycle_profiles as lifecycle
from tools.serve_service import package

ROOT = lifecycle.ROOT
KEY = "realtime_transcription_handoff"
RECEIPT = "realtime-transcription-handoff.json"
# One issuance, one WebSocket and one denial on the ordinary API for each capacity.
LIMIT = {"primary": 3, "light": 3}
PROOF = ROOT / "docs/evidence/serve-realtime-credential-contract-20261130/candidate.json"
PUBLICATION = ROOT / "docs/evidence/serve-vector-batch-presentation-20261130/delivery.json"
SOURCES = (Path(__file__), PROOF, PUBLICATION, PROOF.with_name("candidate-wire.json"),
           ROOT / "tools/serve_audit/realtime_transcription_handoff.py",
           ROOT / "tools/serve_audit/realtime_credential_evidence.py",
           ROOT / "tools/serve_audit/realtime_credential_business.py",
           ROOT / "tools/serve_audit/realtime_credential_reader.py",
           ROOT / "tools/serve_audit/realtime_credential_redeem.mjs",
           ROOT / "tools/serve_live/profile_acceptance.py",
           ROOT / "tools/serve_live/profile_qualification.py")


def prepare(out, build, deployment, python_sdk):
    proof = package.read(PROOF)
    pub = package.read(PUBLICATION)["publication"]
    package.require(proof["status"] == proof["runtime"]["status"] == "PASS"
                    and proof["grant_requests"] == proof["discrete_websockets"] == 24
                    and proof["preceding_publication"] == pub["publication_revision"]
                    and proof["preceding_engine"] == pub["engine"] and proof["guard"]["status"] == "COMPLETED"
                    and package.sha(PROOF.with_name("candidate-wire.json")) == proof["wire_sha256"]
                    and package.sha(build / "q4t") == proof["candidate"]
                    and package.sha(build / "q4t-ingress") == proof["ingress"],
                    "Credential candidate or issued source differs from the verified business run")
    lifecycle.prepare_from_manifest(out, build, deployment, pub["primary"], history.VECTOR_BATCH_REVIEWED, KEY, SOURCES)
    library, = (Path(python_sdk).parent.parent / "lib").glob("python*/site-packages/openai")
    for role, limit in LIMIT.items():
        path = out / role / "plan.json"
        plan = package.read(path)
        clip = plan["retained_query"]
        package.require(clip["sha256"] == proof["source_audio"]["sha256"] == package.sha(Path(clip["path"]))
                        and clip["expected_transcript"] == proof["source_audio"]["expected_transcript"],
                        "Project recording or expected transcript changed")
        plan[KEY].update(python_sdk=str(python_sdk), files={str(f):package.sha(f)
                         for f in (python_sdk, library / "__init__.py", library / "version.py")})
        plan["limits"][KEY] = limit
        package.save(path, plan)


def business(stage):
    plan, role = stage.plan, stage.plan["name"]
    settings = plan[KEY]
    package.require(all(package.sha(Path(f)) == digest for f,digest in settings["files"].items()),
                    "The selected real SDK differs from the frozen profile")
    owner = "alpha" if role == "primary" else "beta"
    previous = None if role == "primary" else package.read(stage.out.parent / "primary" / RECEIPT)
    stage.same_model()
    stage.budget(KEY, LIMIT[role])
    record, _ = handoff.execute(f"https://127.0.0.1:{plan['public_port']}/v1",
            plan["tls"]["certificate"], stage.keys[owner], owner, settings["python_sdk"],
            Path(plan["sdk_directory"]) / "node_modules/openai", plan["retained_query"], previous)
    package.save(stage.out / RECEIPT, record)
    stage.same_model()


def verify(phase, plan, declared, current):
    role = plan["name"]
    proof = package.read(PROOF)
    previous = None if role == "primary" else package.read(phase.parent / "primary" / RECEIPT)
    handoff.verify(package.read(phase / RECEIPT), "alpha" if role == "primary" else "beta",
                   plan["retained_query"], Catalog.published(), previous)
    original = phase / "previous-profile.json"
    before = profile_record.read(original)
    change = plan[KEY]
    expected = dict(before["capabilities"], protocol_source_sha256=change["protocol"])
    package.require(package.sha(original) == change["previous"] == history.VECTOR_BATCH_REVIEWED[role]
                    and change["release"] == plan["selected_sha256"] == package.read(PUBLICATION)["publication"]["primary"]
                    and package.same_json(declared, expected) and plan["capacity"] == before["capacity"]
                    and plan["binary_sha256"] == proof["candidate"] and plan["ingress_sha256"] == proof["ingress"]
                    and plan["limits"][KEY] == package.read(phase / "result.json")["counts"][KEY] == LIMIT[role]
                    and all(package.sha(f) == plan["sources"][str(f.relative_to(ROOT))] for f in SOURCES),
                    "Credential profile no longer matches the reviewed runtime, source or qualification")
    inherited = before["business"]["live"]["evidence_sha256"]
    package.require(history.VECTOR_BATCH_RECEIPT in inherited, "Missing issued predecessor evidence")
    return {**{k:v for k,v in inherited.items() if k not in current}, RECEIPT: package.sha(phase / RECEIPT)}

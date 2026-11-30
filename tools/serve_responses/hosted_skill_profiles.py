"""Qualify native hosted skill reads on both registered capacity profiles."""
from pathlib import Path

from tools.serve_audit import hosted_skill_handoff as skills
from tools.serve_audit.render_sdk_matrix import CATALOG
from tools.serve_recovery import profile_live_reuse as history, profile_record
from tools.serve_responses import environment_lifecycle_profiles as lifecycle
from tools.serve_service import package


ROOT = lifecycle.ROOT
KEY = 'hosted_skill_handoff'
RECEIPT = 'hosted-skill-handoff.json'
LIMIT = skills.LIMIT
EVIDENCE = ROOT/'docs/evidence/serve-hosted-skill-archives-20261130'
PROOF = EVIDENCE/'native-tool-call.json'
MATRIX = ROOT/'docs/evidence/serve-sdk-method-matrix-20261127'
AUDIT = ROOT/'tools/serve_audit'
SOURCES = (Path(__file__), AUDIT/'hosted_skill_handoff.py', AUDIT/'hosted_skill_registry.mjs',
           AUDIT/'agent_registry_reader.mjs', AUDIT/'agent_registry_business.py', AUDIT/'environment_sdk_business.py',
           AUDIT/'environment_stream_business.py', AUDIT/'environment_stream_reader.mjs',
           AUDIT/'vector_file_handoff.py', AUDIT/'sdk_business_evidence.py', CATALOG, MATRIX/'matrix.json',
           MATRIX/'methods.csv', skills.releases.SOURCE, skills.SUCCESSOR, PROOF, EVIDENCE/'agent-sse-heartbeat.json',
           EVIDENCE/'mounts-cpu.json', ROOT/'tools/serve_live/profile_acceptance.py',
           ROOT/'tools/serve_live/profile_qualification.py')


def prepare(out, build, deployment):
    proof = package.read(PROOF)
    real, resumed = proof['model_session'], proof['reopened_session']
    package.require(proof['status'] == 'PASS_TARGETED_HOSTED_SKILL_BUSINESS' and
                    proof['registered_default_revision'] == 632 and proof['registered_skill_and_template_deleted_before_session']
                    and proof['engine'] == package.sha(build/'q4t') == real['source_runtime'] and
                    proof['ingress'] == package.sha(build/'q4t-ingress') and real['answer'] == '628' and
                    real['document_sha256'] == skills.releases.DOCUMENT_SHA256 and real['invalid_output_done_rejected']
                    and resumed['session'] == real['session'] and resumed['turn'] == real['turn'] and
                    resumed['independent_chat'] == '42' and proof['starts'] == 2 and proof['ports_released'] and
                    proof['default_files_unchanged'] == 20, 'Native hosted skill receipt does not qualify this engine')
    skills.documents()
    manifest = package.sha(deployment/'build/service/manifest.json')
    package.require(manifest == package.read(skills.SUCCESSOR)['publication']['primary'],
                    'Selected default differs from the issued vector file release')
    lifecycle.prepare_from_manifest(out, build, deployment, manifest, history.VECTOR_FILE_HANDOFF_REVIEWED, KEY, SOURCES)
    for role, limit in LIMIT.items():
        path = out/role/'plan.json'
        plan = package.read(path)
        package.require(plan[KEY]['protocol'] == proof['protocol'], 'Build protocol differs from the tested candidate')
        plan['limits'][KEY] = limit
        package.save(path, plan)


def business(stage):
    plan, role = stage.plan, stage.plan['name']
    previous = None if role == 'primary' else package.read(stage.out.parent/'primary'/RECEIPT)
    stage.same_model()
    record = skills.execute(stage.out, role, Path(plan['sdk_directory'])/'node_modules/openai',
                            f"https://127.0.0.1:{plan['public_port']}/v1", stage.keys['alpha'], stage.keys['beta'],
                            plan['tls']['certificate'], skills.documents(), previous)
    stage.budget(KEY, len(record['exchanges']))
    package.save(stage.out/RECEIPT, record)
    stage.same_model()


def verify(phase, plan, declared, current):
    role = plan['name']
    original = phase/'previous-profile.json'
    before = profile_record.read(original)
    change, proof = plan[KEY], package.read(PROOF)
    previous = None if role == 'primary' else package.read(phase.parent/'primary'/RECEIPT)
    record = package.read(phase/RECEIPT)
    skills.check(record, role, skills.documents(), previous)
    expected = dict(before['capabilities'], protocol_source_sha256=proof['protocol'])
    package.require(package.sha(original) == change['previous'] == history.VECTOR_FILE_HANDOFF_REVIEWED[role] and
                    change['release'] == plan['selected_sha256'] and change['protocol'] == proof['protocol'] and
                    plan['capacity'] == before['capacity'] and package.same_json(declared, expected) and
                    plan['binary_sha256'] == proof['engine'] and plan['ingress_sha256'] == proof['ingress'] and
                    plan['limits'][KEY] == LIMIT[role] and
                    package.read(phase/'result.json')['counts'][KEY] == len(record['exchanges']) and
                    all(package.sha(p) == plan['sources'][str(p.relative_to(ROOT))] for p in SOURCES),
                    'Hosted skill handoff changed the reviewed capacity, source, engine or observed request count')
    inherited = before['business']['live']['evidence_sha256']
    package.require(history.VECTOR_FILE_HANDOFF_RECEIPT in inherited, 'Missing previous issued file retrieval evidence')
    return {**{k:v for k,v in inherited.items() if k not in current}, RECEIPT: package.sha(phase/RECEIPT)}


"""Qualify filtered release-file retrieval across the registered primary and light capacities."""
from pathlib import Path

from tools.serve_audit import vector_file_handoff as files
from tools.serve_recovery import profile_live_reuse as history, profile_record
from tools.serve_responses import environment_lifecycle_profiles as lifecycle
from tools.serve_service import package


ROOT = lifecycle.ROOT
KEY = 'vector_file_handoff'
RECEIPT = 'vector-file-handoff.json'
LIMIT = files.LIMIT
DIRECTORY = ROOT / 'docs/evidence/serve-vector-file-filters-20261130'
PROOF = DIRECTORY / 'native-tls.json'
WIRE = DIRECTORY / 'native-tls-wire.json'
SOURCES = (Path(__file__), ROOT/'tools/serve_audit/vector_file_handoff.py',
           ROOT/'tools/serve_audit/vector_file_business.py', ROOT/'tools/serve_audit/vector_file_reader.mjs',
           files.SOURCE, PROOF, WIRE, ROOT/'tools/serve_live/profile_acceptance.py',
           ROOT/'tools/serve_live/profile_qualification.py')


def prepare(out, build, deployment):
    proof = package.read(PROOF)
    package.require(proof['status'] == 'PASS' and proof['registered_revision'] == 630 and
                    proof['engine'] == package.sha(build/'q4t') and proof['ingress'] == package.sha(build/'q4t-ingress') and
                    proof['document_sha256'] == files.DOCUMENT_SHA256 and proof['wire_sha256'] == package.sha(WIRE) and
                    proof['per_sdk'][files.SDK]['file'] and len(proof['per_sdk']) == 6 and
                    proof['model_starts'] == 1 and proof['protected_unchanged'] and proof['independent_chat'] == '42',
                    'Native SDK file search receipt does not qualify this engine')
    files.source_document()
    before = profile_record.read(deployment/'build/service/profile-primary.json')
    caps = proof['capabilities']
    package.require(caps['status'] == 200 and caps['protocol'] == proof['protocol'] and
                    package.same_json(caps['template'], before['capabilities']['template']),
                    'Candidate protocol or template differs from its observed capabilities')
    selected = package.sha(deployment/'build/service/manifest.json')
    lifecycle.prepare_from_manifest(out, build, deployment, selected, history.VAULT_NAME_REVIEWED, KEY, SOURCES)
    for role, limit in LIMIT.items():
        path = out/role/'plan.json'
        plan = package.read(path)
        plan['limits'][KEY] = limit
        package.save(path, plan)


def business(stage):
    plan = stage.plan
    role = plan['name']
    previous = None if role == 'primary' else package.read(stage.out.parent/'primary'/RECEIPT)
    stage.same_model()
    record = files.execute(stage.out, role, Path(plan['sdk_directory'])/'node_modules/openai',
        f"https://127.0.0.1:{plan['public_port']}/v1", stage.keys['alpha'], stage.keys['beta'],
        plan['tls']['certificate'], files.source_document(), previous)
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
    files.check(record, role, files.source_document(), previous)
    expected = dict(before['capabilities'], protocol_source_sha256=proof['protocol'])
    package.require(package.sha(original) == change['previous'] == history.VAULT_NAME_REVIEWED[role] and
                    change['release'] == plan['selected_sha256'] and change['protocol'] == proof['protocol'] and
                    plan['capacity'] == before['capacity'] and package.same_json(declared, expected) and
                    plan['binary_sha256'] == proof['engine'] and plan['ingress_sha256'] == proof['ingress'] and
                    plan['limits'][KEY] == LIMIT[role] and
                    package.read(phase/'result.json')['counts'][KEY] == len(record['exchanges']) and
                    all(package.sha(p) == plan['sources'][str(p.relative_to(ROOT))] for p in SOURCES),
                    'Vector file handoff changed capacity, source, engine or observed request count')
    inherited = before['business']['live']['evidence_sha256']
    package.require(history.VAULT_NAME_RECEIPT in inherited, 'Missing previous vault and credential evidence')
    return {**{k: v for k, v in inherited.items() if k not in current}, RECEIPT: package.sha(phase/RECEIPT)}

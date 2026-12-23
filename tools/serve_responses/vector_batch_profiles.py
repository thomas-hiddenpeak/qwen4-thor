"""Qualify the vector batch wire contract across the registered primary and light profiles."""
from pathlib import Path

from tools.serve_audit import vector_batch_handoff as batches
from tools.serve_recovery import profile_live_reuse as history, profile_record
from tools.serve_responses import environment_lifecycle_profiles as lifecycle
from tools.serve_service import package

ROOT = lifecycle.ROOT
KEY = 'vector_batch_handoff'
RECEIPT = 'vector-batch-handoff.json'
LIMIT = batches.LIMIT
EVIDENCE = ROOT / 'docs/evidence/serve-vector-batch-presentation-20261130'
PROOF = EVIDENCE / 'candidate.json'
SOURCES = (Path(__file__), ROOT/'tools/serve_audit/vector_batch_handoff.py',
           ROOT/'tools/serve_audit/vector_batch_cancel_business.py', ROOT/'tools/serve_audit/vector_file_business.py',
           ROOT/'tools/serve_audit/vector_file_reader.mjs', batches.PUBLICATION, batches.CONTRACT,
           PROOF, EVIDENCE/'candidate-requests.json', EVIDENCE/'cpu.json', EVIDENCE/'native-checks.json',
           ROOT/'tools/serve_live/profile_acceptance.py', ROOT/'tools/serve_live/profile_qualification.py')


def prepare(out, build, deployment):
    proof = package.read(PROOF)
    published = package.read(batches.PUBLICATION)['publication']
    package.require(proof['status'] == 'PASS' and proof['runtime']['status'] == 'PASS' and
                    proof['issued_revision_at_test'] == published['publication_revision'] and
                    proof['issued_engine'] == published['engine'] and proof['control']['answer'] == '634' and
                    proof['candidate_engine'] == package.sha(build/'q4t') and
                    proof['candidate_ingress'] == package.sha(build/'q4t-ingress') and
                    proof['requests_sha256'] == package.sha(EVIDENCE/'candidate-requests.json') and
                    len(proof['execution']) == 6 and all(v['claim']['state'] == 'running' and
                    v['terminal']['cancelled'] == 2 for v in proof['execution'].values()),
                    'Batch contract requires the Thor six-client active cancellation receipt')
    lifecycle.prepare_from_manifest(out, build, deployment, published['primary'],
                                    history.HOSTED_SKILL_REVIEWED, KEY, SOURCES)
    for role, limit in LIMIT.items():
        path = out/role/'plan.json'
        plan = package.read(path)
        package.require(plan[KEY]['protocol'] == proof['protocol'], 'Batch candidate protocol differs')
        plan['limits'][KEY] = limit
        package.save(path, plan)


def business(stage):
    role = stage.plan['name']
    previous = None if role == 'primary' else package.read(stage.out.parent/'primary'/RECEIPT)
    stage.same_model()
    record = batches.execute(stage.out, role, Path(stage.plan['sdk_directory'])/'node_modules/openai',
                             f"https://127.0.0.1:{stage.plan['public_port']}/v1",
                             stage.keys['alpha'], stage.keys['beta'], stage.plan['tls']['certificate'], previous)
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
    batches.verify(record, role, batches.documents(), previous)
    expected = dict(before['capabilities'], protocol_source_sha256=proof['protocol'])
    package.require(package.sha(original) == change['previous'] == history.HOSTED_SKILL_REVIEWED[role] and
                    change['release'] == plan['selected_sha256'] and change['protocol'] == proof['protocol'] and
                    plan['capacity'] == before['capacity'] and package.same_json(declared, expected) and
                    plan['binary_sha256'] == proof['candidate_engine'] and plan['ingress_sha256'] == proof['candidate_ingress'] and
                    plan['limits'][KEY] == LIMIT[role] and
                    package.read(phase/'result.json')['counts'][KEY] == len(record['exchanges']) and
                    all(package.sha(p) == plan['sources'][str(p.relative_to(ROOT))] for p in SOURCES),
                    'Vector batch source, receipt, capacity or transport differs from the reviewed transition')
    inherited = before['business']['live']['evidence_sha256']
    package.require(history.HOSTED_SKILL_RECEIPT in inherited, 'Missing predecessor hosted skill evidence')
    return {**{k:v for k,v in inherited.items() if k not in current}, RECEIPT: package.sha(phase/RECEIPT)}

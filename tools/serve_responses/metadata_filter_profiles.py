"""Read the four original SDK-filtered records on both native service capacities."""
import json
import os
from pathlib import Path
import shutil
import subprocess

from tools.serve_recovery import profile_live_reuse as history, profile_record
from tools.serve_responses import environment_lifecycle_profiles as lifecycle
from tools.serve_service import package

ROOT = lifecycle.ROOT
KEY = 'metadata_filter_handoff'
RECEIPT = 'metadata-filter-handoff.json'
ACTOR = Path(__file__).with_name('metadata_filter_sdk.mjs')
PROOF = ROOT/'docs/evidence/serve-metadata-filters-20261130/native-tls.json'
LIMIT = {'primary': 26, 'light': 30}
SOURCES = (Path(__file__), ACTOR, PROOF, ROOT/'tools/serve_protocol/sdk.mjs',
           ROOT/'tools/serve_live/profile_acceptance.py', ROOT/'tools/serve_live/profile_qualification.py')


def prepare(out, build, deployment):
    proof = package.read(PROOF)
    package.require(proof['status'] == 'PASS' and proof['model_elf_sha256'] == package.sha(build/'q4t')
                    and proof['ingress_elf_sha256'] == package.sha(build/'q4t-ingress')
                    and proof['actor_sha256'] == package.sha(ACTOR), 'Metadata SDK device evidence differs')
    lifecycle.prepare_from_manifest(out, build, deployment, package.sha(deployment/'build/service/manifest.json'),
                                    history.CHATKIT_TICKET_REVIEWED, KEY, SOURCES)
    for role in LIMIT:
        path = out/role/'plan.json'
        plan = package.read(path)
        plan['limits'][KEY] = LIMIT[role]
        package.save(path, plan)


def check(record, role, prior=None):
    create = role == 'primary'
    package.require(role in LIMIT and create == (prior is None), 'Missing or unexpected predecessor')
    rows = record['requests']
    ids = record['ids']
    expected_ids = {'session': 'agent_session_', 'vault': 'vault_', 'credential': 'cred_', 'chat': 'chatcmpl-'}
    package.require(set(ids) == set(expected_ids) and all(isinstance(ids[k], str) and ids[k].startswith(v)
                    for k, v in expected_ids.items()), 'Incorrect stored resource ID')
    package.require(record['sdk'] == '7.47.0' and record['action'] == ('prepare' if create else 'restore')
                    and record['answer'] == '42' and record['records'] == 4
                    and 20 <= len(rows) <= LIMIT[role] and all(isinstance(r['trace'], str) and r['trace'] for r in rows)
                    and len({row['trace'] for row in rows}) == len(rows), 'Incomplete metadata SDK run')
    if prior is not None:
        package.require(ids == prior['ids'] and not {r['trace'] for r in rows}.intersection(
                        r['trace'] for r in prior['requests']), 'Original resources or independent request IDs differ')
    paths = ['/v1/agents/sessions', '/v1/vaults', '/v1/vaults/'+ids['vault']+'/credentials', '/v1/chat/completions']
    long = [row for row in rows if row['filter_count'] == 16]
    package.require(len(long) == (12 if create else 16)
                    and all(row['method'] == 'GET' and 110000 < row['target_bytes'] < 119500
                            and len(row['target_sha256']) == 64
                            and all(c in '0123456789abcdef' for c in row['target_sha256']) for row in long),
                    'Missing full-length list requests')
    for path in paths:
        group = [row for row in long if row['path'] == path]
        order = [('owner', 200), ('owner', 200), ('peer', 404 if path == paths[2] else 200)]
        if not create:
            order.append(('owner', 200))
        package.require([(r['tenant'], r['status']) for r in group] == order
                        and group[0]['target_sha256'] == group[2]['target_sha256']
                        and group[0]['target_sha256'] != group[1]['target_sha256']
                        and (create or group[0]['target_sha256'] == group[3]['target_sha256']),
                        'Filter match, mismatch, tenant or cleanup changed')
    package.require([(r['path'], r['status']) for r in rows if r['status'] >= 400]
                    == [(paths[2], 404), (paths[0], 400)], 'Unexpected API rejection')
    package.require(sum(r['method'] == 'DELETE' and r['status'] == 200 for r in rows) == (0 if create else 4)
                    and [(r['method'], r['path'], r['status']) for r in rows[-1:]] == [('POST', paths[3], 200)],
                    'Deletion or independent Chat missing')


def business(stage):
    plan, out = stage.plan, stage.out
    role = plan['name']
    prior = None if role == 'primary' else package.read(out.parent/'primary'/RECEIPT)
    opts = dict(action='prepare' if prior is None else 'restore', sdk=plan['sdk_directory'],
                base=f"https://127.0.0.1:{plan['public_port']}/v1",
                key=stage.keys['alpha'], other=stage.keys['beta'], ids=prior['ids'] if prior else {})
    stage.same_model()
    proc = subprocess.run([shutil.which('node') or 'node', ACTOR], text=True, input=json.dumps(opts),
                          capture_output=True, env=dict(os.environ, NODE_EXTRA_CA_CERTS=plan['tls']['certificate']),
                          timeout=130)
    if proc.returncode:
        message = proc.stderr
        for key in stage.keys.values():
            message = message.replace(key, '[redacted]')
        (out/'metadata-filter-sdk.stderr').write_text(message[:16000])
        raise RuntimeError('Metadata SDK failed for '+role)
    record = json.loads(proc.stdout)
    stage.budget(KEY, len(record['requests']))
    package.save(out/RECEIPT, record)
    check(record, role, prior)
    stage.same_model()


def verify(phase, plan, declared, current):
    role = plan['name']
    original = phase/'previous-profile.json'
    before = profile_record.read(original)
    change, proof = plan[KEY], package.read(PROOF)
    record = package.read(phase/RECEIPT)
    check(record, role, None if role == 'primary' else package.read(phase.parent/'primary'/RECEIPT))
    expected = dict(before['capabilities'], protocol_source_sha256=proof['protocol'])
    package.require(package.sha(original) == change['previous'] == history.CHATKIT_TICKET_REVIEWED[role]
                    and package.same_json(declared, expected) and plan['capacity'] == before['capacity']
                    and change['release'] == plan['selected_sha256'] and change['protocol'] == proof['protocol']
                    and plan['binary_sha256'] == proof['model_elf_sha256']
                    and plan['ingress_sha256'] == proof['ingress_elf_sha256']
                    and plan['limits'][KEY] == LIMIT[role]
                    and package.read(phase/'result.json')['counts'][KEY] == len(record['requests'])
                    and all(package.sha(path) == plan['sources'][str(path.relative_to(ROOT))] for path in SOURCES),
                    'Metadata handoff changed the profile, source or binary identity')
    inherited = before['business']['live']['evidence_sha256']
    package.require(history.CHATKIT_TICKET_RECEIPT in inherited, 'Missing issued browser credential evidence')
    return {**{k:v for k,v in inherited.items() if k not in current}, RECEIPT:package.sha(phase/RECEIPT)}

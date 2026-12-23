"""Verify a wide vault survives the transition between reviewed native capacities."""
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess

from tools.serve_recovery import profile_live_reuse as history, profile_record
from tools.serve_responses import environment_lifecycle_profiles as lifecycle
from tools.serve_service import package

ROOT = lifecycle.ROOT
KEY = 'vault_metadata_handoff'
RECEIPT = 'vault-metadata-handoff.json'
ACTOR = Path(__file__).with_name('vault_metadata_handoff_sdk.mjs')
PROOF = ROOT/'docs/evidence/serve-vault-create-metadata-20261130/native-tls.json'
LIMIT = {'primary': 6, 'light': 11}
SOURCES = (Path(__file__), ACTOR, PROOF, ROOT/'tools/serve_protocol/sdk.mjs',
           ROOT/'tools/serve_responses/vault_metadata_sdk.mjs',
           ROOT/'tools/serve_live/profile_acceptance.py',
           ROOT/'tools/serve_live/profile_qualification.py')


def prepare(out, build, deployment):
    proof = package.read(PROOF)
    package.require(proof['status'] == 'PASS' and proof['registered_revision'] == 626
                    and proof['engine'] == package.sha(build/'q4t')
                    and proof['ingress'] == package.sha(build/'q4t-ingress')
                    and proof['actor_sha256'] == package.sha(ROOT/'tools/serve_responses/vault_metadata_sdk.mjs')
                    and proof['metadata_fields'] == 1024 and proof['create_bytes'] > 20 << 20,
                    'Vault device receipt does not qualify this candidate')
    lifecycle.prepare_from_manifest(out, build, deployment,
        package.sha(deployment/'build/service/manifest.json'), history.METADATA_FILTER_REVIEWED,
        KEY, SOURCES)
    for role, limit in LIMIT.items():
        path = out/role/'plan.json'
        plan = package.read(path)
        plan['limits'][KEY] = limit
        package.save(path, plan)


def metadata_digest(marker):
    entries = {'q4t_marker': marker, '界'*256: 'long key', 'value': '🌍'*8192}
    entries.update({f'k-{i}': str(i) for i in range(len(entries), 1024)})
    digest = hashlib.sha256()
    for key in sorted(entries):
        line = json.dumps([key, entries[key]], ensure_ascii=False, separators=(',', ':'))
        digest.update((line+'\n').encode())
    return digest.hexdigest()


def check(record, role, previous=None):
    primary = role == 'primary'
    package.require(role in LIMIT and primary == (previous is None)
                    and record['role'] == role and record['sdk'] == '7.47.0',
                    'Wrong vault service capacity, SDK or predecessor')
    ident, marker, rows = record['id'], record['marker'], record['requests']
    package.require(isinstance(ident, str) and re.fullmatch(r'vault_[A-Za-z0-9_-]+',ident)
                    and isinstance(marker, str) and re.fullmatch(r'[a-f0-9]{32}', marker)
                    and record['fields'] == 1024 and record['answer'] == '42'
                    and record['metadata_sha256'] == metadata_digest(marker),
                    'Vault identity, full metadata or independent Chat differs')
    vaults = '/v1/vaults'
    item = vaults+'/'+ident
    if primary:
        expected = [('POST', vaults, 201), ('GET', item, 200), ('POST', item, 200),
                    ('GET', item, 404), ('GET', vaults, 200)]
    else:
        expected = [('GET', item, 200), ('GET', item, 404), ('POST', item, 400),
                    ('GET', item, 200), ('GET', vaults, 200), ('POST', item, 200),
                    ('GET', vaults, 200), ('GET', vaults, 200), ('DELETE', item, 200),
                    ('GET', vaults, 200)]
        package.require(all(record[k] == previous[k] for k in ('id','marker','metadata_sha256'))
                        and not {r['trace'] for r in rows}.intersection(r['trace'] for r in previous['requests']),
                        'Restored vault or independent request IDs differ')
    expected.append(('POST','/v1/chat/completions',200))
    package.require(len(rows) == LIMIT[role]
                    and [(r['method'],r['path'],r['status']) for r in rows] == expected
                    and all(r['tenant'] == ('peer' if r['status'] == 404 else 'owner')
                            and isinstance(r['trace'],str) and r['trace'].startswith('req-') for r in rows)
                    and len({r['trace'] for r in rows}) == len(rows),
                    'Missing scoped vault operation, evidence identity, or cleanup')
    package.require(not primary or 32768 < rows[0]['sent_bytes'] < 65536,
                    'Creation did not exercise the wide map inside the original capacity budget')


def business(stage):
    plan, out = stage.plan, stage.out
    role = plan['name']
    prior = None if role == 'primary' else package.read(out.parent/'primary'/RECEIPT)
    opts = dict(role=role, previous=prior, sdk=plan['sdk_directory'],
                base=f"https://127.0.0.1:{plan['public_port']}/v1",
                key=stage.keys['alpha'], other=stage.keys['beta'])
    stage.same_model()
    proc = subprocess.run(['node',ACTOR], text=True, input=json.dumps(opts), capture_output=True,
                          env=dict(os.environ,NODE_EXTRA_CA_CERTS=plan['tls']['certificate']), timeout=125)
    if proc.returncode:
        message = proc.stderr
        for key in stage.keys.values():
            message = message.replace(key,'[redacted]')
        (out/'vault-metadata-sdk.stderr').write_text(message[:16000])
        raise RuntimeError('Vault metadata SDK failed on '+role)
    record = json.loads(proc.stdout)
    stage.budget(KEY,len(record['requests']))
    package.save(out/RECEIPT,record)
    check(record,role,prior)
    stage.same_model()


def verify(phase, plan, declared, current):
    role = plan['name']
    original = phase/'previous-profile.json'
    before = profile_record.read(original)
    change, proof = plan[KEY], package.read(PROOF)
    record = package.read(phase/RECEIPT)
    check(record,role,None if role == 'primary' else package.read(phase.parent/'primary'/RECEIPT))
    expected = dict(before['capabilities'],protocol_source_sha256=proof['protocol'])
    package.require(package.sha(original) == change['previous'] == history.METADATA_FILTER_REVIEWED[role]
                    and package.same_json(declared,expected) and plan['capacity'] == before['capacity']
                    and change['release'] == plan['selected_sha256'] and change['protocol'] == proof['protocol']
                    and plan['binary_sha256'] == proof['engine'] and plan['ingress_sha256'] == proof['ingress']
                    and plan['limits'][KEY] == LIMIT[role]
                    and package.read(phase/'result.json')['counts'][KEY] == len(record['requests'])
                    and all(package.sha(p) == plan['sources'][str(p.relative_to(ROOT))] for p in SOURCES),
                    'Vault metadata handoff changed capacity, request counts, source or runtime identity')
    inherited = before['business']['live']['evidence_sha256']
    package.require(history.METADATA_FILTER_RECEIPT in inherited,'Missing issued metadata-filter evidence')
    return {**{k:v for k,v in inherited.items() if k not in current},RECEIPT:package.sha(phase/RECEIPT)}

"""Verify normalized vault and credential names survive the transition between reviewed native capacities."""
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
KEY = 'vault_name_handoff'
RECEIPT = 'vault-name-handoff.json'
ACTOR = Path(__file__).with_name('vault_name_handoff_sdk.mjs')
PROOF = ROOT/'docs/evidence/serve-vault-name-bounds-20261130/native-tls-corrected.json'
LIMIT = {'primary': 6, 'light': 10}
SOURCES = (Path(__file__), ACTOR, PROOF, ROOT/'tools/serve_protocol/sdk.mjs',
           ROOT/'tools/serve_responses/vault_name_bounds_sdk.mjs',
           ROOT/'tools/serve_live/profile_acceptance.py',
           ROOT/'tools/serve_live/profile_qualification.py')


def prepare(out, build, deployment):
    proof = package.read(PROOF)
    package.require(proof['status'] == 'PASS' and proof['registered_revision'] == 628
                    and proof['engine'] == package.sha(build/'q4t')
                    and proof['ingress'] == package.sha(build/'q4t-ingress')
                    and proof['actor_sha256'] == package.sha(ROOT/'tools/serve_responses/vault_name_bounds_sdk.mjs')
                    and proof['limits'] == dict(raw_unicode_scalars=1048576,trimmed_utf8_bytes=256,credential_metadata_entries=16),
                    'Vault name boundary receipt does not qualify this candidate')
    registered = profile_record.read(deployment/'build/service/profile-primary.json')
    template = registered['capabilities']['template']
    package.require(proof['capabilities']['status'] == 200 and
                    proof['capabilities']['protocol'] == proof['protocol'] and
                    package.same_json(proof['capabilities']['template'], template),
                    'Candidate and registered chat template identities differ')
    lifecycle.prepare_from_manifest(out, build, deployment,
        package.sha(deployment/'build/service/manifest.json'), history.VAULT_METADATA_REVIEWED,
        KEY, SOURCES)
    for role, limit in LIMIT.items():
        path = out/role/'plan.json'
        plan = package.read(path)
        plan['limits'][KEY] = limit
        package.save(path, plan)


def check(record, role, previous=None):
    primary = role == 'primary'
    package.require(role in LIMIT and primary == (previous is None) and record['role'] == role
                    and record['sdk'] == '7.47.0', 'Wrong vault capacity or SDK')
    vault, credential, marker = (record[k] for k in ('vault','credential','marker'))
    ids = {'vault': r'vault_[A-Za-z0-9_-]+', 'credential': r'cred_[A-Za-z0-9_-]+', 'marker': r'[a-f0-9]{32}'}
    package.require(all(isinstance(record[k],str) and re.fullmatch(pattern,record[k]) for k,pattern in ids.items())
                    and record['answer'] == '42', 'Unexpected lookup identity or model answer')
    for char, key in [('界','vault'),('钥','credential')]:
        name = (char*85+'.').encode('utf-8')
        package.require(len(name)==256 and record[key+'_name_sha256']==hashlib.sha256(name).hexdigest(),
                        'Normalized name digest differs')
    base='/v1/vaults'
    item=base+'/'+vault
    credentials=item+'/credentials'
    cred=credentials+'/'+credential
    if primary:
        expected=[('POST',base,201),('POST',credentials,201),('GET',cred,200),
                  ('POST',item,400),('GET',item,404)]
    else:
        package.require(all(record[k]==previous[k] for k in ids) and
                        not {row['trace'] for row in previous['requests']}.intersection(
                            row['trace'] for row in record['requests']), 'Capacity handoff lost its original IDs')
        expected=[('GET',item,200),('GET',cred,200),('GET',cred,404),('POST',credentials,400),
                  ('POST',item,200),('POST',item,200),('DELETE',cred,200),('DELETE',item,200),('GET',base,200)]
    expected.append(('POST','/v1/chat/completions',200))
    rows=record['requests']
    package.require(len(rows)==LIMIT[role] and [(r['method'],r['path'],r['status']) for r in rows]==expected
                    and all(r['tenant']==('peer' if r['status']==404 else 'owner') and
                            isinstance(r['trace'],str) and r['trace'].startswith('req-') for r in rows)
                    and len({r['trace'] for r in rows})==len(rows), 'Wrong vault operation, owner, or request ID')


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
        (out/'vault-name-sdk.stderr').write_text(message[:16000])
        raise RuntimeError('Vault name SDK failed on '+role)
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
    package.require(package.sha(original) == change['previous'] == history.VAULT_METADATA_REVIEWED[role]
                    and package.same_json(declared,expected) and plan['capacity'] == before['capacity']
                    and change['release'] == plan['selected_sha256'] and change['protocol'] == proof['protocol']
                    and plan['binary_sha256'] == proof['engine'] and plan['ingress_sha256'] == proof['ingress']
                    and plan['limits'][KEY] == LIMIT[role]
                    and package.read(phase/'result.json')['counts'][KEY] == len(record['requests'])
                    and all(package.sha(p) == plan['sources'][str(p.relative_to(ROOT))] for p in SOURCES),
                    'Vault name handoff changed capacity, request counts, source or runtime identity')
    inherited = before['business']['live']['evidence_sha256']
    package.require(history.VAULT_METADATA_RECEIPT in inherited,'Missing issued vault metadata evidence')
    return {**{k:v for k,v in inherited.items() if k not in current},RECEIPT:package.sha(phase/RECEIPT)}

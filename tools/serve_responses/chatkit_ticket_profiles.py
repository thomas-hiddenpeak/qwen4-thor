"""Qualify the original browser credentials across the registered capacities."""
import hashlib
import json
import os
import re
from pathlib import Path
import secrets
import shutil
import subprocess
import uuid

from tools.serve_recovery import binding, ledger, profile_live_reuse as reuse, profile_record
from tools.serve_responses import environment_lifecycle_profiles as lifecycle
from tools.serve_service import package as pkg


ROOT = lifecycle.ROOT
KEY = 'chatkit_managed_ticket_handoff'
RECEIPT = 'chatkit-managed-ticket-handoff.json'
ACTOR = Path(__file__).with_name('chatkit_managed_ticket_sdk.mjs')
PROOF = ROOT/'docs/evidence/serve-client-ticket-continuity-20261130/native-tls.json'
SOURCES = (ACTOR, Path(__file__), PROOF, ROOT/'tools/serve_protocol/sdk.mjs',
           ROOT/'tools/serve_recovery/binding.py', ROOT/'tools/serve_recovery/controller.py',
           ROOT/'tools/serve_recovery/native_ingress.py', ROOT/'tools/serve_live/profile_acceptance.py',
           ROOT/'tools/serve_live/profile_qualification.py', ROOT/'tools/serve_realtime/transcription_acceptance.py')
STATUSES = {'primary': [200, 201, 200, 200, 200, 200, 200, 201, 200, 200],
            'light': [200, 401, 200, 401, 200]}
BODY_LIMIT = 8 << 20
SIGNER = 'Q4T_MANAGED_CLIENT_TICKET_KEY_FILE'


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def prepare(out, build, deployment):
    release = deployment/'build/service/manifest.json'
    proof = pkg.read(PROOF)
    pkg.require(proof['model_elf_sha256'] == pkg.sha(build/'q4t') and
                proof['ingress_elf_sha256'] == pkg.sha(build/'q4t-ingress') and
                proof['actor_sha256'] == pkg.sha(ACTOR), 'candidate differs from the device proof')
    lifecycle.prepare_from_manifest(out, build, deployment, pkg.sha(release),
                                    reuse.GRAPHICS_REVIEWED, KEY, SOURCES)
    finish_preparation(out)


def finish_preparation(out):
    for name in STATUSES:
        phase = out/name
        plan = pkg.read(phase/'plan.json')
        pkg.require(KEY in plan and plan['name'] == name and not (phase/'counts.json').exists()
                    and not (phase/'result.json').exists(), 'requires an unused ticket capacity')
        # The acceptance tenant opts in to a 4 MiB registration. Its fixture
        # policy is separate from the sealed deployment and its tenant quotas.
        policy = pkg.read(phase/'client-policy.json')
        alpha, = (c for c in policy['clients'] if c['id'] == 'alpha')
        alpha['max_body_bytes'] = BODY_LIMIT
        for path in (phase/'client-policy.json', phase/'engine/client-policy.json'):
            pkg.save(path, policy)
        plan.update(client_policy_sha256=pkg.sha(phase/'client-policy.json'),
                    installed_policy_sha256=pkg.sha(phase/'engine/client-policy.json'))
        plan['limits'][KEY] = len(STATUSES[name])
        for path in SOURCES:
            plan['sources'][str(path.relative_to(ROOT))] = pkg.sha(path)
        pkg.save(phase/'plan.json', plan)


class Handoff:
    """The driver holds the surviving browser state until both children exit."""
    def __init__(self, state):
        self.alpha = secrets.token_hex(32)
        self.retained = None
        self.signer = binding.chatkit_environment(state, str(uuid.uuid4()))[SIGNER]

    def run(self, stage):
        stage.keys['alpha'] = self.alpha
        stage.ticket_handoff = self
        stage.ingress_options = dict(body_bytes=BODY_LIMIT)
        previous = os.environ.get(SIGNER)
        os.environ[SIGNER] = self.signer
        try:
            stage.run()
        finally:
            if previous is None:
                del os.environ[SIGNER]
            else:
                os.environ[SIGNER] = previous

    def business(self, stage):
        plan = stage.plan
        name = plan['name']
        issue = name == 'primary'
        pkg.require(issue == (self.retained is None), 'browser handoff order differs')
        stage.same_model()
        stage.budget(KEY, len(STATUSES[name]))
        opts = dict(phase='issue' if issue else 'recover', base=f"https://127.0.0.1:{plan['public_port']}/v1",
                    key=stage.keys['alpha'], other=stage.keys['beta'], model='qwen3.8-flash-next',
                    sdk=plan['sdk_directory'], revision=pkg.read(PROOF)['published_baseline_revision'],
                    retained=self.retained)
        binary = shutil.which('node')
        pkg.require(binary is not None, 'Node SDK runtime unavailable')
        actor = subprocess.run([binary, ACTOR], input=json.dumps(opts), text=True, capture_output=True,
            env=dict(os.environ, NODE_EXTRA_CA_CERTS=plan['tls']['certificate']), timeout=115)
        # The SDK hands the original tokens back over a private pipe. Persist
        # only the evidence and a digest of the client state.
        if actor.returncode:
            error = re.sub(r'(?:cksec_|ckpv_|ckup_)[a-zA-Z0-9_.-]+', '[redacted]', actor.stderr)
            for key in stage.keys.values():
                error = error.replace(key, '[redacted]')
            (stage.out/'chatkit-ticket-sdk.stderr').write_text(error[:10000])
            raise RuntimeError('ChatKit browser actor failed for '+name)
        observed = json.loads(actor.stdout)
        if issue:
            self.retained = observed.pop('retained')
        fingerprint = digest(json.dumps(self.retained, sort_keys=True, separators=(',', ':')))
        observed.update(profile=name, browser_state_sha256=fingerprint,
                        forwarding_sha256=digest(stage.token),
                        owner_issuer_sha256=digest(stage.keys['alpha']),
                        peer_issuer_sha256=digest(stage.keys['beta']))
        pkg.save(stage.out/RECEIPT, observed)
        check(observed, name, None if issue else pkg.read(stage.out.parent/'primary'/RECEIPT))
        stage.same_model()


def check(row, name, prior):
    issue = name == 'primary'
    traces = row['traces']
    fields = {'profile', 'version', 'answer', 'traces', 'browser_state_sha256', 'forwarding_sha256',
              'owner_issuer_sha256', 'peer_issuer_sha256', 'bytes' if issue else 'action'}
    pkg.require(set(row) == fields and row['version'] == '7.47.0' and row['profile'] == name
                and row['answer'] == ('5' if issue else '42')
                and [r['status'] for r in traces] == STATUSES[name]
                and all(set(r) == {'status', 'trace'} and isinstance(r['trace'], str)
                        and r['trace'] for r in traces)
                and len({r['trace'] for r in traces}) == len(traces)
                and all(isinstance(row[k], str) and ledger.HASH.fullmatch(row[k])
                        for k in fields if k.endswith('_sha256')), 'ticket business receipt differs')
    if issue:
        pkg.require(prior is None and row['bytes'] == 4194304, 'full workflow was not issued')
    else:
        check(prior, 'primary', None)
        expected = 'issued '+str(pkg.read(PROOF)['published_baseline_revision'])
        pkg.require(row['action'] == expected and row['browser_state_sha256'] == prior['browser_state_sha256']
                    and row['owner_issuer_sha256'] == prior['owner_issuer_sha256']
                    and row['peer_issuer_sha256'] != prior['peer_issuer_sha256']
                    and row['forwarding_sha256'] != prior['forwarding_sha256']
                    and not {r['trace'] for r in traces} & {r['trace'] for r in prior['traces']},
                    'original grant, rotated issuer, model binding or independent traces differ')


def verify(phase, plan, declared, current):
    name = plan['name']
    prior_file = phase/'previous-profile.json'
    before = profile_record.read(prior_file)
    proof, change = pkg.read(PROOF), plan[KEY]
    expected = dict(before['capabilities'], protocol_source_sha256=proof['protocol'])
    pkg.require(pkg.sha(prior_file) == reuse.GRAPHICS_REVIEWED[name] == change['previous']
                and pkg.same_json(expected, declared) and pkg.same_json(plan['capacity'], before['capacity'])
                and plan['selected_sha256'] == change['release'] and change['protocol'] == proof['protocol']
                and plan['binary_sha256'] == proof['model_elf_sha256'] and plan['ingress_sha256'] == proof['ingress_elf_sha256']
                and plan['limits'][KEY] == pkg.read(phase/'result.json')['counts'][KEY] == len(STATUSES[name])
                and all(pkg.sha(path) == plan['sources'][str(path.relative_to(ROOT))] for path in SOURCES),
                'ticket qualification changed another capability, capacity, source or tested binary')
    check(pkg.read(phase/RECEIPT), name, None if name == 'primary' else pkg.read(phase.parent/'primary'/RECEIPT))
    retained = before['business']['live']['evidence_sha256']
    pkg.require(reuse.GRAPHICS_RECEIPT in retained, 'missing qualified graphics predecessor')
    return {**{k:v for k,v in retained.items() if k not in current}, RECEIPT:pkg.sha(phase/RECEIPT)}

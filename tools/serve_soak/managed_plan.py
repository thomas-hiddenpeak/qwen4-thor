"""Read-only v29 registration, provenance and isolated soak plan checks."""
import hashlib
import os
from pathlib import Path
import stat
import subprocess
import uuid

from tools.examples.chat_client import load_json
from tools.serve_audit.refresh_release_handoff import verify_registration
from tools.serve_soak import native_audio, native_contract as contract
from tools.serve_soak.native_contract import require, same_record

ROOT = Path(__file__).resolve().parents[2]
ISSUED = 'docs/evidence/native-device-20261228/issued.json'
BASELINE = 'docs/evidence/serve-tool-registration-20261224/issued.json'
BINDING = str(Path(ISSUED).with_name('binding.json'))
DOCUMENTS = (ISSUED, BASELINE, BINDING, contract.DOCUMENT, native_audio.SPEECH_RECEIPT)
FORMAT = 'q4t-managed-soak-v1'


def read(path):
    return load_json(Path(path).read_bytes())


def sha(path):
    with Path(path).open('rb') as f:
        return hashlib.file_digest(f, 'sha256').hexdigest()


def git(*args):
    return subprocess.check_output(['git', '--no-replace-objects', *args],
                                   cwd=ROOT, text=True, timeout=30).strip()


def installation():
    return Path(git('rev-parse', '--path-format=absolute', '--git-common-dir')).parent/'build'


def sources(commit):
    require(git('rev-parse', 'HEAD') == commit, 'use the frozen validation checkout')
    rows = git('ls-tree', '-r', commit, '--', 'tools', *DOCUMENTS)
    result = {}
    for row in rows.splitlines():
        meta, name = row.split('\t', 1)
        if not name.endswith('.py') and name not in DOCUMENTS:
            continue
        path = ROOT/name
        data = path.read_bytes()
        blob = b'blob '+str(len(data)).encode()+b'\0'+data
        require(path.resolve() == path and meta.split()[1:] == [
            'blob', hashlib.sha1(blob, usedforsecurity=False).hexdigest()],
            'validation source differs from Git: '+name)
        result[name] = hashlib.sha256(data).hexdigest()
    require(set(DOCUMENTS) <= result.keys() and
            {str(p.relative_to(ROOT)) for p in (ROOT/'tools').rglob('*.py')
             if p.is_file()} <= result.keys(), 'unexpected or missing validation sources')
    return result


def stopped(row):
    require(row['state'] == row['desired'] == 'STOPPED' and row['owner'] == 'none'
            and row['stop_durable'] is True and row['cleanup_confirmed'] is True
            and all(row[k] is False for k in ('business_ready', 'live_control',
                'reconciliation_required', 'protected', 'quarantined')),
            'managed service is not cleanly stopped')


def identity(state, service, package, manifest):
    return ['--state', str(state), '--service-id', service,
            '--package', str(package), '--manifest-sha256', manifest]


def inspect_pair(package, build, issued):
    pub = issued['publication']
    verify_registration(build, pub, stopped_handoff=True)
    binding = read(ROOT/BINDING)
    require(sha(ROOT/BINDING) == issued['bindings_sha256'] and
            issued['recovery_pair'] == binding['pair'] and
            issued['approval_sha256'] == binding['proposal'],
            'registration material changed')
    state = build/'service-native-state'
    desc = read(state/'service.json')
    registry = read(state/'version-selection/policy.json')['state']['policy']['registry']
    require(registry['qualification_sha256'] == binding['directions']['forward']
            and read(state/'profile-selection/policy.json')['state']['policy']['selected']
            == 'primary', 'recovery qualification or capacity differs')
    protected = [build/n for n in ('q4t', 'q4t.release.json', 'service.release.json')]
    protected += [state/'ledger.json', state/'service.json']
    protected += [state/n/'policy.json' for n in (
        'client-access', 'client-limits', 'client-usage', 'outer-recovery',
        'service-publication', 'profile-selection', 'version-selection')]
    for role in ('primary', 'fallback'):
        approval = Path('/etc/q4t/approvals')/(pub[role]+'.json')
        st = approval.lstat()
        require(st.st_uid == 0 and st.st_nlink == 1 and stat.S_ISREG(st.st_mode)
                and stat.S_IMODE(st.st_mode) == 0o444 and approval.resolve() == approval
                and sha(approval) == issued['approval_sha256'],
                'administrator approval differs')
        protected.append(approval)
        bundle = package.parent/role
        require(bundle.resolve() == bundle and sha(bundle/'manifest.json') == pub[role],
                'registered package pair changed')
        manifest = read(bundle/'manifest.json')
        require(manifest['version'] == 29 and
                sha(bundle/'engine/manifest.json') == manifest['engine_manifest_sha256'],
                'unexpected managed engine')
        for base, entries in ((bundle, manifest['files']),
                              (bundle/'engine', read(bundle/'engine/manifest.json')['files'])):
            for name, digest in entries.items():
                path = base/name
                require(path.resolve() == path and path.is_relative_to(base)
                        and sha(path) == digest, 'registered file changed: '+name)
    require(package == package.parent/'primary' and
            sha(package/'engine/q4t') == pub['engine'], 'unexpected selected engine')
    args = identity(state, desc['service_id'], package, pub['primary'])
    def query(op, *extra):
        return load_json(subprocess.check_output([package/'bin/q4t', 'service', op,
            *args, *extra], timeout=45, env={'PATH': '/nonexistent'}))
    stopped(query('managed-status'))
    view = query('verify-versions', '--model-dir', read(package/'engine/manifest.json')['model_dir'])
    require(view['cycle_id'] == registry['cycle_id'] and
            view['selected'] == view['launch_payload'] == 'primary' and
            not any(view[k] for k in ('pending', 'fallback_consumed', 'protected',
                                      'role_launch_authority', 'model_actions')),
            'registered cycle is not stable')
    return dict(format=FORMAT, publication=pub, approval=issued['approval_sha256'],
                nvml_worker_lifetime='lease',
                cycle=view['cycle_id'], qualification=registry['qualification_sha256'],
                protected={str(p): sha(p) for p in protected})


def audio_binding(package, manifest):
    # v29 binds the retained v28 profile by digest. Its new live receipt
    # covers different cases, so never look for a v28 witness in that receipt.
    previous = read(ROOT/BASELINE)['day']['package']
    original = Path(previous['package'])
    require(sha(original/'manifest.json') == previous['manifest_sha256'],
            'retained speech manifest changed')
    old = read(original/'manifest.json')
    current = read(package/'profile-primary.json')
    reuse = current['reused_business']
    require(sha(package/'profile-primary.json') ==
            manifest['recovery_profiles']['qualifications']['primary']['evidence_sha256']
            and reuse['previous_manifest_sha256'] == previous['manifest_sha256']
            and reuse['previous'] == sha(original/'profile-primary.json')
            and {'asr', 'tts'} <= set(reuse['retained']), 'speech ancestry changed')
    prior = read(original/'profile-primary.json')
    for name in ('asr', 'tts'):
        key = 'native_'+name
        require(same_record(current['business'][name], prior['business'][name]) and
                same_record(manifest['recovery_profiles']['identity'][key],
                            old['recovery_profiles']['identity'][key]),
                'speech business or backend identity changed')
    return native_audio.binding(original, old, version=3)


def make(out, profile, sid, commit):
    require(os.geteuid() != 0 and str(uuid.UUID(sid, version=4)) == sid and
            out.resolve(strict=True) == out and out.is_relative_to(ROOT/'.q4t-work')
            and out.stat().st_uid == os.getuid() and stat.S_IMODE(out.stat().st_mode) == 0o700,
            'private validation directory and identity required')
    inventory = sources(commit)
    build = installation()
    require(not out.is_relative_to(build) and
            read(build/'service-native-state/service.json')['service_id'] != sid,
            'validation cannot use the installed state')
    package = (build/'service').resolve(strict=True)
    issued = read(ROOT/ISSUED)
    managed = inspect_pair(package, build, issued)
    manifest = read(package/'manifest.json')
    engine = read(package/'engine/manifest.json')
    policy = read(package/'gateway-policy.json')
    clients = read(package/'engine/client-policy.json')['clients']
    alpha, = [c for c in clients if c['id'] == 'alpha']
    require(manifest['ingress_mode'] == 'native' and manifest['resource_mode'] == 'process'
            and manifest['tls'] is False and not engine['settings']['application_state']['directory']
            and policy['listen_host'] == '127.0.0.1' and
            policy['allowed_client_cidrs'] == ['127.0.0.1/32'] and
            alpha['requests_per_minute'] >= 30 and alpha['tokens_per_minute'] >= 6000,
            'expected the original native loopback policy with isolated data')
    return dict(version=3, managed=managed, scenario='native_soak_audio_'+profile,
        **contract.configuration(profile, audio=True), service_id=sid,
        audio_roundtrip=audio_binding(package, manifest), output=str(out),
        package=dict(package=str(package), manifest_sha256=issued['publication']['primary']),
        sources=inventory, source_commit=commit, requests=contract.requests('qwen3.8-flash-next'),
        day_run_owner='user', automatic_request_replay=False, performance_acceptance=False,
        package_reused_unchanged=True, default_changed=False)


def check(path, digest):
    require(path.name == 'plan.json' and path.resolve(strict=True) == path and
            sha(path) == digest, 'expected the pinned original validation plan')
    plan = read(path)
    contract.validate_plan(plan)
    expected = make(path.parent, plan['profile'], plan['service_id'], plan['source_commit'])
    require(same_record(plan, expected), 'managed plan or installed state differs')
    return plan

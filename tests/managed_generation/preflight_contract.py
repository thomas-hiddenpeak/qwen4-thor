"""Exercise a synthetic private publication. No production registration writes."""
import fcntl
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import uuid

if not __debug__:
    raise SystemExit('Assertions required')

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / 'tests/native_service_host'), str(ROOT)]
import deployment_contract as d
from tools.serve_recovery import ledger, profile_policy, profile_store, store


def publish(root, package, digest):
    """Build an isolated fixture, with its own service ID and root identity."""
    sid = str(uuid.uuid4())
    binding = d.access_store.binding(root, sid)
    default = root / 'test-only'
    default.mkdir(mode=0o700)
    for name in ('publication', 'deployment'):
        (root / (name + '.lock')).touch(mode=0o600)
    manifest = (package / 'manifest.json').read_bytes()
    assert hashlib.sha256(manifest).hexdigest() == digest
    bundle = json.loads(manifest)
    registry = bundle['recovery_profiles']
    policy = profile_policy.initial(registry, store.stamp(), bundle['recovery_profile_policy'])
    profile_store.initialize_bound(binding, policy)
    engine = package / 'engine'
    base = json.loads((engine / 'manifest.json').read_bytes())
    data = {name: base['files'][name] for name in ('q4t', 'q4t.release.json')}
    request = str(uuid.uuid4())
    previous = dict(version=1, service_id=sid, package=str(package), manifest_sha256='5' * 64)
    desc = dict(previous, version=2, manifest_sha256=digest, deployment_revision=1,
                deployment_id=request)
    d.deployment.write_descriptor(root, desc)
    d.journals(binding, d.deployment.Store, d.dp.initial(previous), desc, request)
    decision = dict(status='PASS_FIXTURE_ONLY', acceptance='ACCEPT_FIXTURE_ONLY',
                    engine_binary_sha256=data['q4t'], manifest_sha256=digest)
    record = dict(recovery_accepted=True, package=str(package), manifest_sha256=digest,
                  acceptance=decision['acceptance'], acceptance_sha256=ledger.digest(decision),
                  state=str(root), engine_binary_sha256=data['q4t'],
                  engine_release_sha256=data['q4t.release.json'], service_id=sid)
    generation = dict(version=1, format='q4t-default-generation-v1', root=str(default),
                      service_id=sid, package=str(package), manifest_sha256=digest,
                      files={**data, 'service.release.json': ledger.digest(record),
                             'service.acceptance.json': ledger.digest(decision)})
    selected = d.files.record(generation)
    prior = dict(selected, generation_sha256='8' * 64, manifest_sha256='5' * 64)
    d.journals(binding, d.publication.Store, d.pp.initial(default, prior), selected, request)
    private = default / d.files.DIRECTORY
    private.mkdir(mode=0o700)
    owner = default.stat()
    d.put(private / 'owner.json', dict(version=1, root=str(default), service_id=sid,
                                      state=binding, root_identity=[owner.st_dev, owner.st_ino]))
    target = d.files.generation(default, selected)
    target.parent.mkdir(mode=0o700)
    target.mkdir(mode=0o700)
    for name in ('generation.json', 'intent.json'):
        d.put(target / name, generation)
    for name, sha in data.items():
        assert d.put(target / name, (engine / name).read_bytes(),
                     0o500 if name == 'q4t' else 0o600) == sha
    d.put(target / 'service.release.json', record)
    d.put(target / 'service.acceptance.json', decision)
    (target / 'service').symlink_to(package)
    if 'hosted_shell' in base:
        (target / 'hosted-shell').symlink_to('service/engine/hosted-shell')
    (private / 'current').symlink_to(target.relative_to(private))
    for name in d.files.ALIASES:
        (default / name).symlink_to(d.files.DIRECTORY + '/current/' + name)
    return desc, base['model_dir']


def exercise(adapter, package, digest, scratch, mode):
    with tempfile.TemporaryDirectory(dir=scratch) as tmp:
        state = Path(tmp)
        config, model = publish(state, package, digest)
        run = state / 'run'
        run.mkdir(mode=0o700)
        before = (state / 'profile-selection/policy.json').read_bytes()
        command = [adapter, package, digest, model, config['service_id'], state, run, mode]
        result = subprocess.run(command, timeout=30, capture_output=True,
                                env={'PATH': '/nonexistent'})
        assert result.returncode == 0 and not result.stderr, (mode, result.returncode,
                                                               result.stderr[:180])
        assert result.stdout in (b'', b'host_wait\n')
        waited = bool(result.stdout)
        assert not waited or mode == 'host'
        policy = json.loads((state / 'profile-selection/policy.json').read_bytes())['state']['policy']
        profile_policy.validate(policy)
        assert before != (state / 'profile-selection/policy.json').read_bytes()
        assert policy['completed_generation'] == 0
        target = profile_policy.selected_for_launch(policy)
        if mode != 'host':
            light = mode in ('light', 'pressure')
            assert target == ('light' if light else 'primary')
            if light:
                assert policy['pending']['reason'] == ('cold_memory_capacity' if mode == 'light'
                                                       else 'confirmed_memory_fault')
        assert len(list(run.glob('model-*/client-policy.json'))) == int(not waited)
        for path in ('publication.lock', 'deployment.lock', 'service-publication/writer.lock',
                     'service-deployment/writer.lock', 'profile-selection/writer.lock'):
            with (state / path).open('r+b') as handle:
                fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        print('PASS', mode, 'wait' if waited else target, flush=True)
        return dict(mode=mode, selection=target, memory_wait=waited, grants=int(not waited),
                    locks_released=5, barrier_revoked=mode in ('barrier', 'withdraw', 'rename'),
                    model_starts=0)


def verify(adapter, package, digest, scratch):
    os.umask(0o077)
    assert os.geteuid() != 0 and scratch.is_relative_to(ROOT / '.q4t-work')
    scratch.mkdir(mode=0o700)
    results = [exercise(adapter, package, digest, scratch, mode) for mode in
               ('primary', 'light', 'pressure', 'stale', 'insufficient', 'blocked',
                'alter', 'stop', 'barrier', 'early', 'withdraw', 'rename', 'host')]
    (scratch / 'result.json').write_text(json.dumps(results, indent=2) + '\n')


if __name__ == '__main__':
    verify(Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve(),
           sys.argv[3], Path(sys.argv[4]).resolve())

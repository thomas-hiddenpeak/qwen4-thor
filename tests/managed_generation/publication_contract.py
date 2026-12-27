"""Manual Thor L2. Always use gpu_exclusive with an inherited lease.

Only the test fixtures use the original Python contracts. All state creation,
version changes, replay and the optional service run go through the native CLI.
"""
import ctypes
import fcntl
import hashlib
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
from types import SimpleNamespace
import uuid

if not __debug__:
    raise SystemExit('Assertions required')

sys.path.insert(0, str(Path(__file__).resolve().parent))
from owner_contract import ROOT, read, exchange, store
from previous_boot import transact
from tools.serve_recovery import access_policy, profile_policy, quota_policy
from tools.serve_recovery import access_store, deployment, initialization, ledger
from tools.serve_recovery import outer_store, profile_manager, profile_store
from tools.serve_recovery import publication, publication_journal, publication_policy, quota_store
from tools.serve_recovery import usage_store


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def uid():
    return str(uuid.uuid4())


class Fixture:
    def __init__(self, exe, work, packages):
        self.exe, self.work, self.packages = exe, work, packages
        self.fd = int(os.environ['Q4T_MANAGED_LEASE_FD'])
        self.sid = uid()
        self.state, self.default = work/'state', work/'default'
        for directory in (work, self.state, self.default):
            directory.mkdir(mode=0o700)
        self.binding = access_store.binding(self.state, self.sid)
        self.model = read(packages[0][0]/'engine/manifest.json')['model_dir']
        self.lease = read(packages[0][0]/'manifest.json')['lock_path']
        assert self.fd >= 3 and os.path.samefile(f'/proc/self/fd/{self.fd}', self.lease)
        self.releases = []
        for index, (package, digest) in enumerate(packages):
            assert sha(package/'manifest.json') == digest
            # Rebind only a private copy of the release metadata. The original
            # business decision and its exact bytes remain mandatory.
            original = read(package.parent/'service.release.json')
            decision = package.parent/'service-acceptance.json'
            assert original['manifest_sha256'] == digest and original['package'] == str(package)
            assert original['acceptance_sha256'] == sha(decision)
            target = work/f'{index}.release.json'
            target.write_bytes(ledger.canonical(dict(original, state=str(self.state),
                                service_id=self.sid, acceptance_record=str(decision))))
            self.releases.append(target)

    def identity(self, target):
        package, digest = self.packages[target]
        return ['--state', self.state, '--service-id', self.sid, '--package', package,
                '--manifest-sha256', digest]

    def args(self, target, before=None, revision=0, generation=None):
        args = [*self.identity(target), '--model-dir', self.model, '--request-id', uid()]
        if before is None:
            return ['managed-init', *args]
        args.extend(['--expected-revision', str(revision), '--expected-manifest-sha256',
                     self.packages[before][1], '--root', self.default])
        if generation:
            return ['managed-rollback', *args, '--generation-sha256', generation]
        release = self.releases[target]
        return ['managed-publish', *args, '--release', release, '--release-sha256', sha(release)]

    def call(self, args, expected=0, **options):
        env = {'PATH': '/nonexistent', 'Q4T_MANAGED_LEASE_FD': str(self.fd)}
        if cut := options.pop("cut", None):
            name, edge, count = cut
            env.update(LD_PRELOAD=str(self.work.parent/"cut.so"),
                       Q4T_TEST_PUBLISH_FILE=name, Q4T_TEST_PUBLISH_EDGE=edge,
                       Q4T_TEST_PUBLISH_COUNT=str(count))
        result = subprocess.run([self.exe, 'service', *args], env=env, pass_fds=(self.fd,),
                                timeout=165, stdin=subprocess.DEVNULL,
                                capture_output=True, **options)
        assert result.returncode == expected, (args[0], result.returncode, result.stderr[:160])
        assert b'/home/' not in result.stdout + result.stderr
        if expected:
            return
        assert not result.stderr
        return json.loads(result.stdout)

    def verify(self, index, revision):
        package, digest = self.packages[index]
        desc = deployment.read_descriptor(self.state)
        assert desc['manifest_sha256'] == digest and desc['service_id'] == self.sid
        with store.Store(self.state, self.sid) as writer:
            assert writer.service_contract and writer.state['desired'] == 'STOPPED'
            assert not any(writer.state['active'].values())
        journals = {}
        for family in (access_store, quota_store, usage_store, outer_store, profile_store,
                       deployment, publication):
            if not revision and family is publication:
                continue
            with access_store.open_bound(self.binding, family.Store) as journal:
                journals[family] = journal.head['state']['policy']
        assert journals[deployment]['current'] == desc
        assert journals[outer_store]['enabled'] and journals[outer_store]['pending'] is None
        deployment.consistent_clients(journals[access_store], journals[quota_store], desc)
        profile_manager.matches(journals[profile_store], read(package/'manifest.json'))
        if not revision:
            assert initialization.load_intent(self.state, package, digest)['phase'] == 'complete'
            for name, family in [('access', access_store), ('limits', quota_store),
                                 ('usage', usage_store)]:
                assert deployment.initial_policy(name, desc) == journals[family]
            return
        policy = journals[publication]
        assert policy['revision'] == revision and policy['phase'] == 'stable'
        assert self.default.joinpath('service').resolve(strict=True) == package
        request = desc['deployment_id']
        intent = publication.load_intent(self.state, desc, request)
        prepared = publication_policy.prepare(intent['base'], intent['target'], request,
                                              intent['rollback'])
        assert policy == publication_policy.finish(prepared)
        for family in (deployment, publication):
            receipts = read(self.state/family.Store.directory_name/'policy.json')['state']['receipts']
            assert [r['id'] for r in receipts[-2:]] == [
                publication_journal.transaction_id(request, phase) for phase in ('prepare', 'finish')]
        status = self.call(['managed-status', *self.identity(index)])
        assert status['state'] == 'STOPPED' and status['cleanup_confirmed']
        print('PASS native and original readers', revision, flush=True)
        return status


    def protected(self):
        names = ['ledger.json', 'outer-initialization.json'] + [
            family + '/policy.json' for family in ('client-access', 'client-limits',
                                                   'client-usage', 'outer-recovery')]
        return [sha(self.state/name) for name in names]

    def rotate(self):
        # Real policy transitions retain the ownership history of revoked keys.
        with access_store.open_bound(self.binding) as journal:
            value = journal.head['state']['policy']
            self.new_key = uuid.uuid4().hex
            rows = [dict(id=r['id'], api_keys=[self.new_key] if i == 0 else [])
                    for i, r in enumerate(value['clients'])]
            journal.transact(uid(), 0, access_policy.from_keys(rows, value))
        with access_store.open_bound(self.binding, quota_store.Store) as journal:
            value = journal.head['state']['policy']
            clients = [dict(row, requests_per_minute=32) for row in value['clients']]
            journal.transact(uid(), 0, quota_policy.desired(value, clients))
        with access_store.open_bound(self.binding, profile_store.Store) as journal:
            value = journal.head['state']['policy']
            light = profile_policy.prepare(value, 'light', 'cold_memory_capacity', uid(), 0,
                                          store.stamp())
            journal.transact(uid(), 0, light)

    def business(self, target):
        # Reap only the owner of this private installation.
        assert ctypes.CDLL(None).prctl(36, 1, 0, 0, 0) == 0
        identity = self.identity(target)
        status = self.call(['managed-status', *identity])
        assert status['state'] == 'STOPPED'
        launch = ['managed-run', '--daemon', '--startup-timeout-ms', '145000', *identity,
                  '--model-dir', self.model, '--lease', self.lease,
                  '--expected-revision', str(status['revision']),
                  '--expected-outer-revision', str(status['outer_revision'])]
        gateway = read(self.packages[target][0]/'gateway-policy.json')
        assert gateway['listen_host'] == '127.0.0.1'
        owner = None
        try:
            receipt = self.call(launch)
            owner = receipt['owner_pid']
            assert owner > 1 and receipt['business_ready']
            case = SimpleNamespace(c=SimpleNamespace(ports=[gateway['listen_port']]))
            exchange(case, gateway['clients'][0]['api_key'], 401)
            chat = exchange(case, self.new_key, 200, chat=True)
            assert self.call(['managed-status', *identity])['owner_pid'] == owner
            print('PASS authenticated Chat', chat, flush=True)
        finally:
            end = self.call(['managed-stop', *identity])
            assert end['cleanup_confirmed'] and end['stop_durable']
            if owner:
                assert os.waitpid(owner, 0) == (owner, 0)
        assert end['state'] == 'STOPPED' and end['charged_total'] == 1
        assert not list(self.state.glob('managed-*'))
        with socket.socket() as sock:
            sock.settimeout(1)
            assert sock.connect_ex(('127.0.0.1', gateway['listen_port'])) != 0
        assert read(self.state/'client-usage/policy.json')['state']['policy']['phase'] == 'sealed'
        return dict(chat=chat, revoked=401, charged=1, sealed=True, stopped=True)


def run(f, mode):
    root = f.state
    result = dict(mode=mode, rejected=[], cuts=[], revisions=[], model_starts=0)

    def reject(name, args):
        f.call(args, 1)
        result['rejected'].append(name)

    def cut(args, name, edge='after', count=1):
        f.call(args, 75, cut=(name, edge, count))
        result['cuts'].append([name, edge, count])
        print('PASS interrupted', name, edge, count, flush=True)

    def checked(index, revision):
        f.verify(index, revision)
        result['revisions'].append(revision)

    faults = mode == 'interrupt'
    init = f.args(0)
    if faults:
        cut(init, 'ledger.json', 'before')
        reject('changed init', f.args(0))
        cut(init, 'client-usage.json')
        cut(init, 'service.json', 'before')
    assert f.call(init)['initialized']
    assert f.call(init)['replayed']
    checked(0, 0)
    first = f.args(0, 0)
    if faults:
        saved = root/'client-limits/policy.json'
        old = saved.rename(f.work/'saved')
        reject('published journal missing', init)
        assert not saved.exists()
        old.rename(saved)
        reject('wrong release hash', first[:-1] + ['0'*64])
        original = read(f.releases[0])
        bad = f.work/'rejected.json'
        decision = f.work/'decision.json'
        decision.write_bytes(ledger.canonical(dict(status='FAILED')))
        bad.write_bytes(ledger.canonical(dict(original, acceptance_record=str(decision),
                                              acceptance_sha256=sha(decision))))
        reject('failed decision', first[:-3] + [bad, '--release-sha256', sha(bad)])
        assert not list(f.default.iterdir())
        cut(first, 'q4t', 'before')
        staged, = f.default.glob('.q4t-publication/generations/*/q4t.new')
        with staged.open('r+b') as out:
            out.truncate(131071)
        cut(first, 'service-publication.json')
        cut(first, 'policy.json', 'before')
        pending = root/'service-publication/policy.pending'
        exact = pending.read_bytes()
        pending.write_bytes(b'!' + exact[1:30])
        reject('foreign pending', first)
        assert pending.read_bytes() == b'!' + exact[1:30]
        pending.write_bytes(exact[:80])
        cut(first, 'service.json')
    generation = f.call(first)['generation_sha256']
    assert f.call(first)['replayed']
    checked(0, 2)
    upgrade = f.args(1, 0, 2)
    if faults:
        reject('stale revision', f.args(1, 0, 4))
        reject('wrong predecessor', f.args(1, 1, 2))
        reject('absent history', f.args(1, 0, 2, '9'*64))
        reject('wrong rollback target', f.args(1, 0, 2, generation))
        with store.Store(root, f.sid) as writer:
            transact(writer, 'desired', state='RUNNING')
        reject('running intent', upgrade)
        with store.Store(root, f.sid) as writer:
            transact(writer, 'desired', state='STOPPED')
        for name in ['publication.lock', 'deployment.lock', 'outer-runtime.lock', 'guardian.lock',
                     'writer.lock', 'client-access/writer.lock', 'profile-selection/writer.lock']:
            with (root/name).open('r+b') as handle:
                fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                reject(name, upgrade)
        (root/'version-selection.json').touch()
        reject('version cycle', upgrade)
        (root/'version-selection.json').unlink()
        reserve = root/'version-checkpoints-reserve'
        reserve.mkdir()
        reject('checkpoint reserve', upgrade)
        reserve.rmdir()
        (root/'service.json.new').symlink_to(root/'ledger.json')
        reject('foreign descriptor stage', upgrade)
        (root/'service.json.new').unlink()
    f.rotate()
    profiles = root/'profile-selection/policy.json'
    prior = read(profiles)['state']['policy']
    protected = f.protected()
    if faults:
        cut(upgrade, 'policy.json')
        reject('competing publication', f.args(1, 0, 2))
        cut(upgrade, 'policy.json')
        cut(upgrade, 'policy.json', 'before')
        pending = root/'profile-selection/policy.pending'
        pending.write_bytes(pending.read_bytes()[:79])
        cut(upgrade, 'service.json', 'before')
        cut(upgrade, 'current', 'before')
        cut(upgrade, 'current')
        cut(upgrade, 'policy.json')
        cut(upgrade, 'policy.json', 'before')
    assert f.call(upgrade)['revision'] == 4
    assert f.call(upgrade)['replayed']
    checked(1, 4)
    assert protected == f.protected()
    after = read(profiles)['state']['policy']
    assert after['revision'] == prior['revision'] + 1
    assert after['registry_sha256'] != prior['registry_sha256']
    for key in ['history', 'pending', 'clock', 'profiles', 'completed_generation', 'selected']:
        assert after[key] == prior[key]
    assert after['not_before_ns'] >= prior['not_before_ns']
    if mode == 'retained':
        assert after['format'] == 'q4t-profile-selection-v2'
        proof = after['history_bindings'][prior['pending']['request_id']]
        assert proof == dict(registry_sha256=prior['registry_sha256'],
                             profiles=prior['profiles'], execution=None)
        reject('unqualified reverse migration', f.args(0, 1, 4, generation))
        checked(1, 4)
        assert protected == f.protected() and read(profiles)['state']['policy'] == after
        return dict(result, history_bound=True, protected=True)
    if mode == 'business':
        result['service'] = f.business(1)
        result['model_starts'] = 1
    protected = f.protected()
    rollback = f.args(0, 1, 4, generation)
    if faults:
        cut(rollback, 'service.json')
        reject('changed rollback generation', rollback[:-1]+['0'*64])
        cut(rollback, 'policy.json')
    assert f.call(rollback)['rollback']
    assert f.call(rollback)['replayed']
    checked(0, 6)
    assert protected == f.protected()
    assert (f.default/'.q4t-publication/current').readlink().name == generation
    if faults:
        reject('spent request', upgrade)
        reject('changed release', first[:-1]+['0'*64])
        assert f.protected() == protected
    for name in ('publication', 'deployment', 'guardian', 'writer', 'outer-runtime'):
        with (root/(name+'.lock')).open('r+b') as handle:
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    return dict(result, preserved=6, stopped=True, rollback=True, leases_released=5)


if __name__ == '__main__':
    os.umask(0o077)
    exe, work, primary, approved, fallback, second, mode = sys.argv[1:]
    work = Path(work).resolve()
    assert os.geteuid() != 0 and work.is_relative_to(ROOT/'.q4t-work')
    assert mode in ('interrupt', 'business', 'retained')
    result = run(Fixture(Path(exe).resolve(), work, [(Path(primary), approved),
                                                    (Path(fallback), second)]), mode)
    (work/'result.json').write_text(json.dumps(result, indent=2)+'\n')

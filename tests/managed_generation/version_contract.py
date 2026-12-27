"""L2 Thor version admission. Use gpu_exclusive with an inherited lease.

The operator supplies one qualified, immutable registration intent as input.
The old writer creates version state under a new, private service identity.
The owner, inspection, publication and managed business path are native.
"""
from copy import deepcopy
import fcntl
import json
import os
from pathlib import Path
import subprocess
import sys

if not __debug__:
    raise SystemExit('Assertions required')

sys.path.insert(0, str(Path(__file__).resolve().parent))
from publication_contract import Fixture, ROOT, ledger, read, sha, store, transact, uid
from tools.serve_recovery import access_store, publication_files, root_checkpoints
from tools.serve_recovery import profile_policy, profile_store
from tools.serve_recovery import version_policy as policy, version_store


class Registered(Fixture):
    def call(self, args, expected=0, **options):
        if args[0] == 'managed-run' and not expected:
            args = [*args, '--version-cycle-id', self.cycle]
        return super().call(args, expected, **options)

    def seed(self, original):
        self.cycle = uid()
        registration = deepcopy(original['registration'])
        registration['registry']['cycle_id'] = self.cycle
        registration['bootstrap_boot_id'] = store.stamp().boot_id
        candidate = policy.initial(registration['registry'], registration['bootstrap_boot_id'])
        self.initial = dict(format=original['format'], registration=registration,
                            candidate=candidate, binding=self.binding, previous=None)
        pool = self.state/'version-registrations'
        pool.mkdir(mode=0o700)
        self.intent = pool/(self.cycle+'.json')
        self.head = self.state/'version-selection/policy.json'
        publication_files.immutable_json(self.intent, self.initial)
        access_store.bootstrap_bound(self.binding, candidate, version_store.Store)
        self.inspect = ['verify-versions', *self.identity(0), '--model-dir', self.model]
        self.passed = []
        self.denied = []

    def compare(self, label):
        before = self.stable()
        with version_store.open_bound(self.binding) as writer:
            value = writer.head['state']['policy']
        actual = self.call(self.inspect)
        assert actual == dict(policy.describe(value), registrations=getattr(self, "registrations", 1),
                              format='q4t-managed-versions-v1')
        assert self.stable() == before
        self.passed.append(label)
        print('PASS', label, flush=True)
        return value

    def stable(self):
        return [*self.protected(), sha(self.head), sha(self.intent),
                sha(self.state/'profile-selection/policy.json')]

    def deny(self, label, command=None, reason=None):
        before = self.stable()
        result = subprocess.run(
            [self.exe, 'service', *(command or self.inspect)], capture_output=True,
            env={'PATH': '/nonexistent', 'Q4T_MANAGED_LEASE_FD': str(self.fd)},
            pass_fds=(self.fd,), stdin=subprocess.DEVNULL, timeout=25)
        assert result.returncode == 1 and not result.stdout, (label, result.returncode)
        assert b'/home/' not in result.stderr and self.sid.encode() not in result.stderr
        if reason:
            assert reason.encode() in result.stderr, (label, result.stderr[:140])
        assert before == self.stable()
        self.denied.append(label)

    def reject_launch(self, label, reason, cycle=True, resume=False):
        identity = self.identity(0)
        status = self.call(['managed-status', *identity])
        args = ['managed-resume' if resume else 'managed-run', *identity,
                '--model-dir', self.model, '--lease', self.lease,
                '--expected-revision', str(status['revision']),
                '--expected-outer-revision', str(status['outer_revision'])]
        if cycle:
            args += ['--version-cycle-id', self.cycle if cycle is True else cycle]
        self.deny(label, args, reason)
        assert self.call(['managed-status', *identity]) == status

    def corrupt(self, path, label, edit):
        data = path.read_bytes()
        value = json.loads(data)
        edit(value)
        try:
            path.write_bytes(ledger.canonical(value))
            self.deny(label)
        finally:
            path.write_bytes(data)

    def policy_edit(self, label, edit):
        # Recompute every unkeyed envelope digest after the change. Each
        # denial must exercise the actual contract under test.
        def mutate(envelope):
            state = envelope['state']
            current = state['policy']
            edit(current)
            if current['revision']:
                state['receipts'][-1].update(
                    policy_sha256=ledger.digest(current),
                    request_sha256=ledger.digest(dict(
                        expected_revision=current['revision']-1, policy=current)))
            envelope['sha256'] = ledger.digest(state)
        self.corrupt(self.head, label, mutate)

    def checks(self):
        self.reject_launch('missing cycle pin', 'expected managed version cycle', False)
        self.reject_launch('different cycle', 'expected managed version cycle', uid())
        self.deny('publication on live cycle', self.args(1, 0, 2))
        for path in (self.state/'root-version-transfer.json',
                     self.state/'root-version-transfer.json.new',
                     self.state/'version-selection.json.pending',
                     self.state/'version-selection.json.new',
                     self.intent.with_suffix('.json.new'),
                     self.head.with_suffix('.pending')):
            path.write_bytes(b'{')
            try:
                self.deny(path.name.replace(self.cycle, 'cycle'))
                if path.name == 'policy.pending':
                    self.reject_launch('pending head startup', None)
            finally:
                path.unlink()
        reserve = self.state/'version-registrations-reserve'
        reserve.mkdir(mode=0o700)
        duplicate = reserve/self.intent.name
        duplicate.write_bytes(self.intent.read_bytes())
        self.deny('duplicate pool')
        duplicate.unlink()
        with (self.head.parent/'writer.lock').open('rb') as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            self.deny('busy version journal')
            self.reject_launch('busy journal startup', 'journal busy')
        marker = self.state/'version-selection.json'
        marker.rename(self.work/'marker')
        try:
            self.deny('missing permanent binding')
            self.reject_launch('partial registration startup', None, False)
        finally:
            (self.work/'marker').rename(marker)
        self.corrupt(self.intent, 'foreign state',
                     lambda v: v['binding'].update(service_id=uid()))
        self.corrupt(self.intent, 'different seed',
                     lambda v: v['candidate'].update(boot_id=uid()))
        self.corrupt(self.intent, 'different primary path',
                     lambda v: v['registration']['root'].update(package='/absent'))
        self.corrupt(self.intent, 'different retained controller',
                     lambda v: v['registration']['payloads']['fallback']['binding'].update(
                         controller_sha256='0'*64))
        self.corrupt(self.intent, 'different fallback decision',
                     lambda v: v['registration']['fallback_acceptance']['decision'].update(
                         sha256='0'*64))
        self.policy_edit('wrong permit',
                         lambda v: v['registry'].update(compatibility_sha256='0'*64))
        self.policy_edit('selection without completion', lambda v: v.update(selected='fallback'))

    def commit(self, candidate):
        with version_store.open_bound(self.binding) as writer:
            writer.transact(uid(), candidate['revision']-1, candidate)

    def exercise(self, initial):
        def proof(name, gen):
            return dict(desired='RUNNING', boot_id=initial['boot_id'],
                        payload_sha256=initial['registry']['payloads'][name]['manifest_sha256'],
                        generations={role: gen for role in policy.ROLES},
                        termination_requested=False, **{key: True for key in policy.GUARDS})

        def fail(value, name, gen):
            facts = proof(name, gen)
            fault = dict(role='model', generation=gen, boot_id=facts['boot_id'],
                         payload_sha256=facts['payload_sha256'], kind='native_process_signal',
                         fingerprint='a'*64, signal=11)
            self.commit(policy.observe(value, fault, facts, uid()))

        fail(initial, 'primary', 1)
        pending = self.compare('pending')
        assert pending['selected'] == 'primary'
        self.reject_launch('wrong pending cycle', 'expected managed version cycle', uid())
        self.policy_edit('missing fault', lambda v: v.update(faults=[]))
        self.policy_edit('lost switch', lambda v: v.update(switch=None))
        self.policy_edit('foreign switch', lambda v: v['switch']['generations'].update(model=2))
        self.policy_edit('unrecognized fault',
                         lambda v: [e.update(signal=15) for e in
                                    [v['faults'][0], v['switch']['fault']]])
        self.commit(policy.finish(pending, proof('fallback', 2),
                                  pending['registry']['payloads']['fallback']['binding_sha256']))
        confirmed = self.compare('confirmed')
        self.reject_launch('wrong confirmed cycle', 'expected managed version cycle', uid())
        self.policy_edit('lost role advance',
                         lambda v: v['completed']['generations'].update(gateway=1))
        self.policy_edit('wrong completion',
                         lambda v: v['completed'].update(binding_sha256='c'*64))
        fail(confirmed, 'fallback', 2)
        terminal = self.compare('exhausted')
        self.reject_launch('exhausted startup', 'recovery exhausted')
        self.policy_edit('stale terminal',
                         lambda v: v['terminal_fault'].update(generation=1))
        self.commit(policy.resume(terminal, store.stamp().boot_id))
        self.compare('resumed exhausted')
        self.reject_launch('exhausted after resume', 'recovery exhausted')
        with store.Store(self.state, self.sid) as writer:
            transact(writer, 'desired', state='RUNNING')
        self.reject_launch('running resume', 'recovery exhausted', resume=True)
        stopped = self.call(['managed-stop', *self.identity(0)])
        assert stopped['stop_durable'] and stopped['cleanup_confirmed']
        marker = root_checkpoints.identity(self.binding, sha(self.intent), self.cycle)
        root_checkpoints.write(self.state, marker, terminal)
        self.compare('checkpoint')
        self.policy_edit('terminal refund', lambda v: v.update(terminal_fault=None))
        self.policy_edit('full refund', lambda v: v.update(
            terminal_fault=None, completed=None, selected='primary', faults=[], switch=None))
        target = self.state/'version-checkpoints'/(self.cycle+'.json')
        self.corrupt(target, 'foreign checkpoint',
                     lambda v: v['identity'].update(registration_sha256='a'*64))
        target.unlink()
        self.deny('lost checkpoint')
        self.reject_launch('missing checkpoint startup', None)
        assert self.call(['managed-replay', *self.identity(0)])
        assert self.call(['managed-status', *self.identity(0)])['stop_durable']


if __name__ == '__main__':
    os.umask(0o077)
    binary, work, source, mode = sys.argv[1:]
    work = Path(work).resolve()
    assert os.geteuid() and work.is_relative_to(ROOT/'.q4t-work')
    assert mode in ('checks', 'business', 'staged')
    original = read(Path(source))
    pair = [original['registration']['payloads'][key]['descriptor']
            for key in ('primary', 'fallback')]
    fixture = Registered(Path(binary).resolve(), work,
                         [(Path(d['package']), d['manifest_sha256']) for d in pair])
    fixture.call(fixture.args(0))
    fixture.call(fixture.args(0, 0))
    fixture.seed(original)
    initial = fixture.compare('primary')
    if mode in ('business', 'staged'):
        fixture.rotate()
        if mode == 'staged':
            # Reconstruct an interruption after a real profile successor was
            # staged and synced, immediately before the atomic head rename.
            current = fixture.state/'profile-selection/policy.json'
            prior = current.read_bytes()
            token = uid()
            with access_store.open_bound(fixture.binding, profile_store.Store) as writer:
                value = writer.head['state']['policy']
                writer.transact(token, value['revision'],
                                profile_policy.resume(value, store.stamp()))
            pending = current.with_suffix('.pending')
            current.rename(pending)
            current.write_bytes(prior)
            saved = sha(pending)
            assert fixture.call(fixture.inspect)['selected'] == 'primary'
            assert sha(pending) == saved and current.read_bytes() == prior
        before = sha(fixture.head)
        outcome = fixture.business(0)
        if mode == 'staged':
            assert not pending.exists()
            assert [r['id'] for r in read(current)['state']['receipts']].count(token) == 1
            outcome['profile_replayed_once'] = True
        assert sha(fixture.head) != before
        result = read(fixture.head)['state']['policy']
        assert result == dict(initial, revision=initial['revision'] + 2)
        fixture.compare('stopped')
    else:
        fixture.checks()
        fixture.exercise(initial)
        assert not read(fixture.state/'ledger.json')['state']['generations']['model']
        outcome = dict(model_starts=0, stopped=True, repair_available=True)
    with (fixture.head.parent/'writer.lock').open('rb') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    print('PASS', mode, len(fixture.passed), len(fixture.denied), flush=True)
    (work/'result.json').write_text(json.dumps(dict(
        mode=mode, inspections=fixture.passed, rejected=fixture.denied,
        journal_released=True, outcome=outcome), indent=2)+'\n')

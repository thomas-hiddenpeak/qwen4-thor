"""Compare the native managed journal with the old reader on disposable state."""
from collections import Counter
from copy import deepcopy
from pathlib import Path
import json
import os
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from tools.serve_recovery import ledger, store, test_ledger as old

SERVICE = old.SERVICE
BOOT = old.BOOT
PROOF = old.PROOF
STAMP = ledger.Stamp(BOOT, ledger.SECOND)
COUNTS = Counter()


class Native:
    def __init__(self, binary, root):
        self.process = subprocess.Popen([binary], cwd=root, text=True,
            stdin=subprocess.PIPE, stdout=subprocess.PIPE)

    def ask(self, op, **args):
        self.process.stdin.write(json.dumps(dict(op=op, **args)) + '\n')
        self.process.stdin.flush()
        return json.loads(self.process.stdout.readline())

    def ok(self, op, **args):
        result = self.ask(op, **args)
        assert 'result' in result, (op, result)
        COUNTS[op] += 1
        return result['result']

    def reject(self, op, **args):
        assert 'error' in self.ask(op, **args), op
        COUNTS['rejected'] += 1

    def exit(self):
        self.process.stdin.close()
        assert self.process.wait(timeout=3) == 0
        self.process.stdout.close()


def decisions(native):
    reference = ledger.transition

    def compare(state, request, stamp):
        args = dict(state=state, request=request, boot=stamp.boot_id,
                    ns=stamp.monotonic_ns)
        try:
            expected, receipt = reference(state, request, stamp)
        except ledger.LedgerError:
            native.reject('transition', **args)
            raise
        actual = native.ok('transition', **args)
        assert ledger.canonical(actual) == ledger.canonical(expected)
        assert ledger.canonical(actual['last']['reply']) == ledger.canonical(receipt)
        return expected, receipt

    with mock.patch.object(ledger, 'transition', compare):
        suite = unittest.defaultTestLoader.loadTestsFromTestCase(old.LedgerTests)
        tests = unittest.TextTestRunner().run(suite)
        assert tests.wasSuccessful()
        COUNTS['reference_scenarios'] = tests.testsRun
        # Gateway remains independently eligible and may outlive its controller.
        machine = old.Machine()
        machine.send('desired', state='MAINTENANCE')
        assert machine.start('gateway')['reason'] == 'operator_intent'
        machine.send('desired', state='RUNNING')
        weak = dict(PROOF, resources_safe=False, lease_continuous=False,
                    device_usable=False)
        for name in ('model', 'controller', 'gateway'):
            for field in PROOF:
                machine.send('authorize', role=name, proof=dict(PROOF, **{field: False}))
                if machine.state['active'][name]:
                    machine.retire(name)
        machine.clock.advance(901)
        assert machine.send('authorize', role='gateway', proof=weak)['allowed']
        machine.start('controller')
        machine.start('model')
        for i in range(17):
            machine.send('fault', generation=1, fingerprint=ledger.digest(i),
                         unknown=False)
        assert machine.state['quarantine'] == 'failure_history_full'
        machine.send('quarantine', reason='device_failure')
        machine.retire('model')
        machine.retire('controller')
        machine.retire('gateway')
        machine.send('desired', state='STOPPED')
        machine.send('acknowledge', reason='failure_history_full')
        assert machine.start("controller")["reason"] == "operator_intent"
        machine.send("desired", state="RUNNING")
        machine.clock.advance(901)
        machine.start('controller')
        machine.clock.boot = old.NEXT_BOOT
        assert machine.start('model')['reason'] == 'controller_not_current'

    state = machine.state
    native.ok('validate', state=state)
    for name in list(state):
        broken = deepcopy(state)
        del broken[name]
        native.reject('validate', state=broken)
    for key, invalid in (
        ('revision', [True, 2**63, -1, 1.0]),
        ('quarantine', ['unknown', [], 0]),
        ('service_id', [BOOT, 'bad']),
        ('desired', [False, 'BAD']),
        ('policy', ['q4t-recovery-v2']),
        ('clock.logical_ns', [-1, 2**63]),
        ('attempts.gateway', [[0] * 4, [1, 0], [True]]),
        ('attempts.model', [[0] * 7, [2**63 - 1]]),
        ('active.controller.ticket', ['bad', 0]),
        ('active.controller.owner.pid', [0, False]),
        ('active.controller.owner.start_ticks', [0, 2**63]),
        ('active.controller.owner.boot_id', ['invalid']),
        ('active.controller.phase', ['ready', 'authorized']),
        ('active.controller.controller_generation', [0, 2**63]),
        ('last.reply.revision', [0, True]),
        ('last.digest', ['f'*65, 'A'*64]),
        ('last.reply.result', [None, {'huge': 'x'*65536}])):
        parts = key.split('.')
        for value in invalid:
            broken = deepcopy(state)
            target = broken
            for field in parts[:-1]:
                target = target[field]
            target[parts[-1]] = value
            native.reject('validate', state=broken)
    for field in ('revision', 'logical_ns', 'generation'):
        s = ledger.new_state(SERVICE, STAMP)
        if field == 'revision':
            s = deepcopy(state)
            s['revision'] = s['last']['reply']['revision'] = 2**63 - 1
        elif field == 'logical_ns':
            s['clock']['logical_ns'] = 2**63 - 1
        else:
            s['desired'] = 'RUNNING'
            s['generations']['gateway'] = 2**63 - 1
        native.reject('transition', state=s, boot=BOOT, ns=STAMP.monotonic_ns+1,
                      request=old.request(s, 'authorize', role='gateway', proof=PROOF))


def snapshot(root):
    return {f.name: (f.stat().st_ino, f.stat().st_mtime_ns, f.read_bytes())
            for f in root.iterdir()}


def filesystem(native, root, binary):
    def prepare(fenced=True):
        if root.exists():
            for p in root.iterdir():
                p.unlink()
        with store.Store(root, SERVICE, initialize=True, clock=lambda: STAMP) as db:
            if fenced:
                db.require_service_contract()
            db.transact(old.request(db.state, 'desired', state='RUNNING'))
            native.reject('open')
            native.reject('inspect')
            return db.state

    def issue(before):
        return old.request(before, 'authorize', role='controller', proof=PROOF)

    def tx(request, **extra):
        return dict(request=request, boot=BOOT, ns=STAMP.monotonic_ns, **extra)

    for fenced in (True, False):
        before = prepare(fenced)
        assert native.ok('inspect')['service_contract_v2'] is fenced
        assert native.ok('open') == before
        with unittest.TestCase().assertRaises(BlockingIOError):
            store.Store(root, SERVICE)
        request = issue(before)
        expected, receipt = ledger.transition(before, request, STAMP)
        assert native.ok('apply', **tx(request, fault='short')) == receipt
        disk = snapshot(root)
        assert native.ok('apply', **tx(request)) == receipt
        native.reject('apply', **tx(dict(request, operation='fault')))
        assert snapshot(root) == disk
        native.ok('close')
        with store.Store(root, SERVICE, clock=lambda: STAMP) as db:
            assert db.state == expected and db.service_contract is fenced
            assert db.transact(request) == receipt
            db.transact(old.request(db.state, 'retired', role='controller',
                                    ticket=request['id'], verified=True))
        assert not native.ok('inspect')['roles']['controller']['active']
    print('PASS mixed writers, locks, short writes, duplicate and conflicting requests')

    for failure in ('rename', 'sync', 'partial', 'exit'):
        state = prepare()
        request = issue(state)
        expected, reply = ledger.transition(state, request, STAMP)
        if failure == 'exit':
            child = Native(binary, root.parent)
            child.ok('open')
            try:
                child.ask('apply', **tx(request, fault=failure))
            except json.JSONDecodeError:
                pass
            child.process.stdin.close()
            assert child.process.wait(timeout=3) == 89
            child.process.stdout.close()
        else:
            native.ok('open')
            native.reject('apply', **tx(request, fault=failure))
            native.reject('apply', **tx(request))
            native.ok('close')
        if failure != 'sync':
            disk = snapshot(root)
            native.reject('inspect')
            assert snapshot(root) == disk
        if failure == 'partial':
            native.reject('open')
            assert snapshot(root) == disk
        else:
            assert native.ok('open') == expected
            assert native.ok('apply', **tx(request)) == reply
            native.ok('close')
            with store.Store(root, SERVICE) as db:
                assert db.state == expected
    print('PASS pre-rename process exit, rename failure, lost directory sync, partial freeze')

    for case in ('wrong', 'lost-fence', 'wrong-revision', 'missing', 'duplicate',
                 'bad-service', 'mode', 'hardlink', 'symlink', 'fifo', 'checksum',
                 'unknown-contract', 'non-prefix', 'oversize', 'two-pending'):
        before = prepare()
        head = root/store.STATE
        pending = root/store.PENDING
        fence = root/store.CONTRACT_PENDING
        data = json.loads(head.read_bytes())
        if case in ('wrong', 'lost-fence', 'wrong-revision', 'two-pending'):
            after, _ = ledger.transition(before, issue(before), STAMP)
            data.update(previous_sha256=ledger.digest(before), state=after,
                        sha256=ledger.digest(after))
            if case == 'wrong':
                data['previous_sha256'] = ledger.digest('another')
            if case == 'lost-fence':
                del data['service_contract']
            if case == 'wrong-revision':
                after['revision'] += 1
                after['last']['reply']['revision'] += 1
                data['sha256'] = ledger.digest(after)
            if case == 'two-pending':
                fence.touch(mode=0o600)
            pending.touch(mode=0o600)
            pending.write_bytes(ledger.canonical(data))
        elif case == 'missing':
            head.unlink()
        elif case == 'duplicate':
            head.write_bytes(b'{"state":{},' + head.read_bytes()[1:])
        elif case == 'bad-service':
            (root/store.LOCK).write_bytes(ledger.canonical(dict(version=1,service_id=BOOT)))
        elif case == 'mode':
            head.chmod(0o640)
        elif case == 'hardlink':
            (root/'other').hardlink_to(head)
        elif case == 'symlink':
            head.rename(root/'other')
            head.symlink_to('other')
        elif case == 'fifo':
            head.unlink()
            os.mkfifo(head, 0o600)
        elif case == 'checksum':
            data['state']['desired'] = 'STOPPED'
            head.write_bytes(ledger.canonical(data))
        elif case == 'unknown-contract':
            data['service_contract'] = 'unknown'
            head.write_bytes(ledger.canonical(data))
        elif case == 'non-prefix':
            fence.touch(mode=0o600)
            fence.write_bytes(b'x')
        else:
            head.write_bytes(b' ' * (ledger.MAX_BYTES + 1025))
        native.reject('inspect')
        native.reject('open')
    before = prepare(False)
    fence = root/store.CONTRACT_PENDING
    fence.touch(mode=0o600)
    fence.write_bytes(ledger.canonical(dict(json.loads((root/store.STATE).read_bytes()),
        service_contract=store.SERVICE_CONTRACT))[:130])
    native.reject('inspect')
    assert native.ok('open') == before
    native.ok('close')
    assert native.ok('inspect')['service_contract_v2']
    with store.Store(root, SERVICE) as db:
        assert db.service_contract and db.state == before
    print('PASS contract fence repair, malformed data and identity rejection')

    for target in (store.LOCK, store.STATE, 'root'):
        before = prepare()
        native.ok('open')
        if target == 'root':
            root.rename(root.parent/'original')
            root.mkdir(mode=0o700)
            for f in (root.parent/'original').iterdir():
                (root/f.name).touch(mode=0o600)
                (root/f.name).write_bytes(f.read_bytes())
        else:
            path = root/target
            (root/'replacement').touch(mode=0o600)
            (root/'replacement').write_bytes(path.read_bytes())
            (root/'replacement').replace(path)
        disk = snapshot(root)
        native.reject('apply', **tx(issue(before)))
        assert snapshot(root) == disk
        native.ok('close')
    print('PASS name replacement refused for lock, head and directory')

    state = prepare()
    args = dict(operation='authorize', args=dict(role='controller', proof=PROOF))
    result = native.ok('worker', **args)
    assert result['snapshot'] == state and result['result']['allowed']
    assert result['id'] == result['result']['grant']['ticket']
    with store.Store(root, SERVICE) as db:
        assert db.state['active']['controller'] == result['result']['grant']
        assert db.state['revision'] == result['revision']
    disk = snapshot(root)
    assert native.ok('worker', operation='desired', args={'state':'STOPPED'},
                     stall=True) == 'frozen'
    assert snapshot(root) == disk
    print('PASS private worker, memory samples, durable grant, timeout and child reap')


def run(binary, path):
    native = Native(binary, path)
    try:
        decisions(native)
        filesystem(native, path/'fixture', binary)
    finally:
        native.exit()
    print('PASS counts', json.dumps(COUNTS, sort_keys=True))


if __name__ == '__main__':
    with tempfile.TemporaryDirectory(dir=Path(sys.argv[2]).resolve()) as temp:
        run(Path(sys.argv[1]).resolve(), Path(temp))

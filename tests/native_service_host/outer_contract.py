"""Private Thor host checks for existing managed outer recovery journals."""
from copy import deepcopy
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
from selection_contract import BOOT, SERVICE, SECOND, Compare, uid
from resource_contract import binding as resource
from tools.serve_recovery import access_store, ledger, outer_manager, outer_store
from tools.serve_recovery import outer_policy as policy, store, test_outer_policy
from tools.serve_recovery.test_outer_reconcile import cycle, transact

if not __debug__:
    raise SystemExit('Enable assertions')

START = ledger.Stamp(BOOT, SECOND)


def clock(stamp):
    return dict(boot=stamp.boot_id, ns=stamp.monotonic_ns)


def request(ticket, binding=None):
    args = dict(ticket=ticket, manifest_sha256='c'*64,
                cleanup_verified=True, identity_valid=True,
                custody=dict(supervisor=dict(pid=10, start_ticks=42, boot_id=BOOT),
                             instance_token=uid(701), tree_scope=uid(702)))
    if binding is not None:
        args['resource'] = binding
    return args


def compare(c):
    reference = policy.change

    def change(value, operation, args, stamp):
        fields = dict(value=value, operation=operation, args=args, **clock(stamp))
        try:
            expected = reference(value, operation, args, stamp)
        except ledger.LedgerError:
            c.reject('outer-change', **fields)
            raise
        c.same(expected, 'outer-change', **fields)
        c.same(True, 'outer-transition', previous=value, candidate=expected)
        return expected

    with mock.patch.object(policy, 'change', change):
        tests = unittest.defaultTestLoader.loadTestsFromTestCase(test_outer_policy.PolicyTests)
        assert unittest.TextTestRunner().run(tests).wasSuccessful()
    c.same(policy.initial(SERVICE, START), 'outer-initial', **clock(START))
    v = change(policy.initial(SERVICE, START), 'configure', dict(enabled=True), START)
    core = ledger.new_state(SERVICE, START)
    core['desired'] = 'RUNNING'
    original = resource()
    original['publication']['record']['boot_id'] = BOOT
    args = dict(request(uid(1), original), core=core)
    charged = change(v, 'request', args, START)
    for path, bad in [('total', 0), ('enabled', False), ('protected', True),
                      ('pending.core_sha256', '1'*64), ('pending.boot_id', uid(501)),
                      ('pending.serial', 2), ('pending.custody.tree_scope', uid(18)),
                      ('last.result.allowed', False), ('last.args.ticket', uid(502)),
                      ('pending.resource.publication.runtime_gid', 100),
                      ('pending.resource.publication.service_id', uid(505)),
                      ('clock.logical_ns', True), ('revision', 2**63)]:
        altered = deepcopy(charged)
        target = altered
        keys = path.split('.')
        for key in keys[:-1]:
            target = target[key]
        target[keys[-1]] = bad
        c.reject('outer-transition', previous=v, candidate=altered)
    for field in list(args):
        if field != 'resource':
            c.reject('outer-change', value=v, operation='request',
                     args={k: val for k, val in args.items() if k != field}, **clock(START))
    for n in range(50):
        v = change(v, 'request', dict(args, ticket=uid(n+20)),
                   ledger.Stamp(BOOT, START.monotonic_ns+n*SECOND*30))
        if v['pending']:
            v = change(v, 'retired', dict(ticket=uid(n+20), verified=True),
                       ledger.Stamp(BOOT, START.monotonic_ns+n*SECOND*30))
        elif n > 2:
            assert v['protected']
    assert v['total'] == 3 and not v['starts']
    print('PASS outer policy equivalence, admission bounds and altered transitions')


def initialize(root, fenced=True):
    with store.Store(root, SERVICE, initialize=True, clock=lambda: START) as core:
        if fenced:
            core.require_service_contract()
    binding = access_store.binding(root, SERVICE)
    seed = policy.initial(SERVICE, START)
    outer_store.initialize_bound(binding, seed)
    outer_manager.write_intent(root, dict(format=outer_manager.FORMAT, binding=binding,
                                         initial=seed, phase='complete'))
    return binding


def read(root):
    return json.loads((root/'outer-recovery/policy.json').read_bytes())


def commit(c, root, op, args, stamp=START, txid=None):
    current = read(root)['state']['policy']
    expected_args = deepcopy(args)
    if op in ('request', 'acknowledge', 'prepare_reboot', 'advance_reboot'):
        expected_args['core'] = json.loads((root/store.STATE).read_bytes())['state']
    after = policy.change(current, op, expected_args, stamp)
    txid = txid or uid(9000+after['revision'])
    receipt = dict(id=txid, revision=after['revision'], policy_sha256=ledger.digest(after),
        request_sha256=ledger.digest(dict(expected_revision=current['revision'], policy=after)),
        replayed=False, live_applied=False, durable=True)
    expected = dict(state=after, receipt=receipt, receipt_sha256=ledger.digest(receipt))
    c.same(expected, 'outer-commit', id=txid, operation=op, args=args, **clock(stamp))
    with outer_store.open_bound(access_store.binding(root, SERVICE)) as prior:
        assert prior.head['state']['policy'] == after
        assert prior.transact(txid, current['revision'], after) == dict(receipt, replayed=True)
    return after


def histories(c, root):
    b = initialize(root)
    old = outer_store.commit_once(b, 'configure', dict(enabled=True), clock=lambda: START)
    assert old['state']['enabled']
    core_file = root/store.STATE
    initial = core_file.read_bytes()
    stopped = commit(c, root, 'request', request(uid(1)))
    assert stopped['last']['result']['reason'] == 'operator_intent'
    assert core_file.read_bytes() == initial
    with store.Store(root, SERVICE, clock=lambda: START) as core:
        transact(core, 'desired', state='RUNNING')
        c.reject('outer-inspect')
        c.reject('outer-commit', id=uid(4), operation='request', args=request(uid(2)),
                 **clock(START))
    before = core_file.read_bytes()
    first = commit(c, root, 'request', request(uid(2)), txid=uid(42))
    assert first['total'] == 1
    c.reject('outer-commit', id=uid(42), operation='request', args=request(uid(2)),
             **clock(START))
    c.reject('outer-commit', id=uid(4), operation='request',
             args=dict(request(uid(2)), core=json.loads(initial)['state']), **clock(START))
    owner = dict(pid=123, start_ticks=12, boot_id=BOOT)
    commit(c, root, 'spawned', dict(ticket=uid(2), owner=owner))
    old = outer_store.commit_once(b, 'retired', dict(ticket=uid(2), verified=True),
                                 clock=lambda: START)
    assert old['state']['pending'] is None
    c.reject('outer-commit', id=uid(3), operation='request',
             args=dict(request(uid(6)), nvml_available=False), **clock(START))
    for n in range(1, 4):
        stamp = ledger.Stamp(BOOT, (1+30*n)*SECOND)
        state = commit(c, root, 'request', request(uid(n+10)), stamp)
        if n < 3:
            commit(c, root, 'retired', dict(ticket=uid(n+10), verified=True), stamp)
    assert state['protected'] and state['total'] == 3
    assert core_file.read_bytes() == before
    commit(c, root, 'configure', dict(enabled=False), stamp)
    c.reject('outer-commit', id=uid(4), operation='acknowledge', args={}, **clock(stamp))
    with store.Store(root, SERVICE, clock=lambda: stamp) as core:
        transact(core, 'desired', state='STOPPED')
    state = commit(c, root, 'acknowledge', {}, stamp)
    assert not state['protected'] and len(state['starts']) == 3
    for i in range(129):
        state = commit(c, root, 'configure', dict(enabled=bool(i%2)), stamp)
    assert len(read(root)['state']['receipts']) == 128
    assert state['total'] == 3
    # An old transaction remains stale after its receipt and all three
    # charged tickets have aged out of the two bounded histories.
    later = ledger.Stamp(BOOT, 1900*SECOND)
    commit(c, root, 'configure', dict(enabled=True), later)
    with store.Store(root, SERVICE, clock=lambda: later) as core:
        transact(core, 'desired', state='RUNNING')
    old_head = read(root)
    assert not old_head['state']['policy']['starts']
    assert not any(x['id'] == uid(42) for x in old_head['state']['receipts'])
    c.reject('outer-commit', 'outer recovery revision conflict', id=uid(42),
             operation='request', args=request(uid(2)), revision=stopped['revision'], **clock(later))
    assert read(root) == old_head
    print('PASS stale decision refused beyond both history windows')
    print('PASS mixed managers, busy core, locked intent, spent charges and 128 receipts')


def interruption(c, root):
    b = initialize(root)
    with store.Store(root, SERVICE, clock=lambda: START) as core:
        transact(core, 'desired', state='RUNNING')
    commit(c, root, 'configure', dict(enabled=True))
    current = root/'outer-recovery/policy.json'
    pending = root/'outer-recovery/policy.pending'
    intent = root/outer_manager.INTENT
    original = current.read_bytes()
    args = request(uid(190))
    with mock.patch.object(access_store.os, 'replace', side_effect=OSError('rename')):
        with unittest.TestCase().assertRaises(OSError):
            outer_store.commit_once(b, 'request', dict(args, core=json.loads(
                (root/store.STATE).read_bytes())['state']), clock=lambda: START)
    completed = pending.read_bytes()
    c.reject('outer-inspect')
    data = json.loads(completed)
    transaction = data['state']['receipts'][-1]['id']
    for variant in ('short', 'predecessor', 'receipt', 'duplicate', 'price'):
        bad = deepcopy(data)
        if variant == 'predecessor':
            bad['previous_sha256'] = 'a'*64
        if variant == 'receipt':
            bad['state']['receipts'][0]['id'] = uid(111)
        if variant == 'duplicate':
            bad['state']['receipts'][0]['id'] = transaction
        if variant == 'price':
            changed = bad['state']['policy']
            changed['enabled'] = False
            receipt = bad['state']['receipts'][-1]
            receipt.update(policy_sha256=ledger.digest(changed),
                request_sha256=ledger.digest(dict(expected_revision=1, policy=changed)))
        bad['sha256'] = ledger.digest(bad['state'])
        raw = completed[:100] if variant == 'short' else ledger.canonical(bad)
        pending.write_bytes(raw)
        c.reject('outer-commit', operation='request', args=args,
                 id=uid(120), **clock(START))
        assert pending.read_bytes() == raw and current.read_bytes() == original
    pending.write_bytes(completed)
    c.reject('outer-commit', operation='request', args=args,
             id=transaction, **clock(START))
    assert current.read_bytes() == completed and not pending.exists()
    after = commit(c, root, 'request', request(uid(191)))
    assert after['last']['result']['reason'] == 'unreconciled_attempt'
    assert after['total'] == 1
    print('PASS old pending commit, altered receipt and price, no redelivery')

    saved = current.read_bytes()
    raw = intent.read_bytes()
    for field in ('initial', 'phase', 'binding', 'service'):
        changed = json.loads(raw)
        if field == 'initial':
            changed['initial']['enabled'] = True
        elif field == 'phase':
            changed['phase'] = 'prepared'
        elif field == 'binding':
            changed['binding']['state_directory'] += '-other'
        else:
            changed['binding']['service_id'] = uid(123)
        intent.write_bytes(ledger.canonical(changed))
        c.reject('outer-inspect')
        c.reject('outer-commit', operation='configure', args=dict(enabled=False),
                 id=uid(120), **clock(START))
    intent.write_bytes(raw)
    for name in [outer_manager.PENDING, 'outer-recovery.json.pending']:
        (root/name).touch(mode=0o600)
        c.reject('outer-inspect')
        (root/name).unlink()
    assert saved == current.read_bytes()
    with outer_store.open_bound(b):
        c.reject('outer-inspect')
    current.unlink()
    c.reject('outer-inspect')
    c.reject('outer-commit', operation='configure', args=dict(enabled=True),
             id=uid(120), **clock(START))
    assert not current.exists()
    print('PASS unpublished initialization, changed identity, busy or lost history')


def fence(c, root):
    initialize(root, fenced=False)
    c.reject('outer-inspect')
    before = read(root)
    for operation, args in [('request', request(uid(1))), ('acknowledge', {}),
                             ('prepare_reboot', {'ticket': uid(1)})]:
        c.reject('outer-commit', 'managed recovery requires service contract v2',
                 operation=operation, args=args, id=uid(18), **clock(START))
    assert read(root) == before
    with store.Store(root, SERVICE) as writer:
        writer.require_service_contract()
    summary = c.call('outer-inspect')
    s = summary.pop('outer')
    assert s == dict(policy.describe(before['state']['policy']), revision=0,
                     initialization_complete=True, automatic_start=False)
    assert summary['service_contract_v2'] and summary['desired'] == 'STOPPED'
    assert not any(name in json.dumps(summary) for name in ('ticket', 'boot_id', SERVICE))
    # Remove the fence after an earlier successful inspection. The held
    # writer must re-read and reject it before applying an outer operation.
    path = root/store.STATE
    data = json.loads(path.read_bytes())
    del data['service_contract']
    path.write_bytes(ledger.canonical(data))
    c.reject('outer-commit', 'managed recovery requires service contract v2',
             operation='request', args=request(uid(1)), id=uid(18), **clock(START))
    assert read(root) == before
    print('PASS same-writer v2 check, earlier joint inspection grants no rights')


def reboot(c, root, bound):
    initialize(root)
    first = resource() if bound else None
    commit(c, root, 'configure', dict(enabled=True))
    with store.Store(root, SERVICE, clock=lambda: START) as writer:
        transact(writer, 'desired', state='RUNNING')
    ticket = uid(101)
    state = commit(c, root, 'request', request(ticket, first))
    owner = dict(pid=100, start_ticks=200, boot_id=BOOT)
    with store.Store(root, SERVICE, clock=lambda: START) as writer:
        cycle(writer, owner, leave=True)
        transact(writer, 'quarantine', reason='device_failure')
        transact(writer, 'desired', state='STOPPED')
    core = root/store.STATE
    before = core.read_bytes()
    for i, op in enumerate(('prepare_reboot', 'advance_reboot')):
        stamp = ledger.Stamp(uid(110+i), SECOND)
        args = dict(ticket=ticket)
        if bound:
            successor = deepcopy(first)
            p = successor['publication']
            p['revision'] += 1+i
            p['record']['boot_id'] = stamp.boot_id
            c.reject('outer-commit', id=uid(121), operation=op,
                     args=args, **clock(stamp))
            bad = deepcopy(successor)
            bad['publication']['runtime_gid'] += 1
            c.reject('outer-commit', id=uid(122), operation=op,
                     args=dict(args, resource=bad), **clock(stamp))
            args['resource'] = successor
        else:
            c.reject('outer-commit', id=uid(121), operation=op,
                     args=dict(args, resource=resource()), **clock(stamp))
        c.reject('outer-commit', id=uid(123), operation=op, args=args, **clock(START))
        state = commit(c, root, op, args, stamp)
        assert state['pending']['cleanup']['boot_id'] == stamp.boot_id
        assert not state['last']['result']['device_authorized']
        assert not state['last']['result']['model_actions']
        assert state['total'] == 1 and core.read_bytes() == before
        if not i:
            with store.Store(root, SERVICE, clock=lambda: stamp) as writer:
                slot = writer.state['active']['model']
                transact(writer, 'retired', role='model', ticket=slot['ticket'], verified=True)
            before = core.read_bytes()
    tampered = json.loads(before)['state']
    tampered['active']['gateway']['ticket'] = uid(899)
    c.reject('outer-change', value=state, operation='advance_reboot',
             args=dict(args,core=tampered), boot=uid(897), ns=SECOND)
    assert core.read_bytes() == before
    print('PASS simulated reboot checkpoints, partial retirement, binding', bound)


def traverse(c, root):
    if os.geteuid() == 0:
        raise RuntimeError('Run this permission check as a regular service account')
    b = initialize(root)
    try:
        root.parent.chmod(0o100)
        assert not os.access(root.parent, os.R_OK)
        with outer_store.open_bound(b) as old:
            expected = old.head['state']['policy']
        summary = c.call('outer-inspect')
        assert summary.get('desired') == 'STOPPED', summary
        assert summary['outer']['revision'] == expected['revision']
        commit(c, root, 'configure', dict(enabled=True))
        assert c.call('outer-inspect')['outer']['enabled']
    finally:
        root.parent.chmod(0o700)
    print('PASS traversal-only parent, original reader, combined check and commit')


class Bound(Compare):
    def __init__(self, process, directory):
        super().__init__(process)
        self.root = directory/'fixture'

    def call(self, op, **fields):
        if op == 'outer-commit' and 'revision' not in fields:
            current = self.root/'outer-recovery/policy.json'
            fields['revision'] = read(self.root)['state']['policy']['revision'] if current.exists() else 0
        return super().call(op, **fields)


def main(exe, work):
    for index, check in enumerate((traverse, histories, interruption, fence,
            lambda c, r: reboot(c, r, False), lambda c, r: reboot(c, r, True))):
        with tempfile.TemporaryDirectory(dir=work) as tmp:
            with subprocess.Popen([exe], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                  cwd=tmp, env={'PATH':'/nonexistent'}) as process:
                c = Bound(process, Path(tmp))
                try:
                    if index == 0:
                        compare(c)
                    check(c, Path(tmp)/'fixture')
                finally:
                    process.stdin.close()
                assert process.wait(timeout=3) == 0
                print('PASS comparisons', c.matches, 'rejections', c.denials)


if __name__ == '__main__':
    main(Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve())

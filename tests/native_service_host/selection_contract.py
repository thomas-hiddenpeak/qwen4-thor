"""Compare the native profile journal and controller decisions with v28.

Run with an isolated build's selection_contracts path. All state is synthetic.
"""
import copy
import fcntl
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import uuid

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tools.serve_recovery import access_store, ledger, profile_memory
from tools.serve_recovery import profile_policy as policy, profile_store
from tools.serve_recovery.test_profile_policy import registry

SECOND = ledger.SECOND
TOTAL = 128 << 30
REGISTRY = registry()
BOOT = str(uuid.UUID(int=2))
SERVICE = str(uuid.UUID(int=1))
BASE = policy.initial(REGISTRY, ledger.Stamp(BOOT, 0))
BINDINGS = dict(format='q4t-profile-bindings-v1',
                registry_sha256=BASE['registry_sha256'],
                policy_sha256=ledger.digest(BASE['configuration']),
                **{k: dict(qualification=v)
                   for k, v in REGISTRY['qualifications'].items()})


def uid(n):
    return str(uuid.UUID(int=1000 + n))


class Compare:
    def __init__(self, process):
        self.process = process
        self.matches = self.denials = 0

    def call(self, op, **fields):
        self.process.stdin.write(ledger.canonical(dict(op=op, **fields)) + b'\n')
        self.process.stdin.flush()
        return json.loads(self.process.stdout.readline())

    def same(self, expected, op, **fields):
        result = self.call(op, **fields)
        assert ledger.canonical(result) == ledger.canonical(expected), (op, result, expected)
        self.matches += 1
        return result

    def reject(self, op, error=None, **fields):
        result = self.call(op, **fields)
        assert set(result) == {'error'}, (op, result)
        if error:
            assert result['error'] == error, result
        self.denials += 1


def transitions(c, historical):
    current = policy.historical(BASE) if historical else BASE
    for i, second in enumerate([0, 301, 3600, 3901, 86400]):
        name = 'light' if i % 2 == 0 else 'primary'
        reason = ('sustained_memory_recovery' if i % 2
                  else 'confirmed_memory_fault')
        row = policy.prepare(current, name, reason, uid(i), i,
                             ledger.Stamp(BOOT, second * SECOND))
        c.same(row, 'prepare', value=current, target=name, reason=reason, id=uid(i),
               generation=i, ns=second * SECOND, boot=BOOT)
        c.same(True, 'transition', value=current, next=row)
        c.same(name, 'validate', value=row)
        c.reject('prepare', 'profile_intent_pending', value=row, target=name, id=uid(9),
                 generation=i, ns=second * SECOND, boot=BOOT, reason=reason)
        for boot in [BOOT, uid(99)]:
            stamp = ledger.Stamp(boot, ledger.DAY * 2)
            resumed = policy.resume(row, stamp)
            c.same(resumed, 'resume', value=row, boot=boot, ns=stamp.monotonic_ns)
            c.same(True, 'transition', value=row, next=resumed)
        ns = (second + 1) * SECOND
        cap = row['profiles'][name]
        wrong = row['profiles'][row['selected']]
        for gen, capacity in [(i, cap), (i + 1, wrong)]:
            c.reject('finish', value=row, generation=gen, capacity=capacity, boot=BOOT, ns=ns)
        current = policy.finish(row, i + 1, cap, ledger.Stamp(BOOT, ns))
        c.same(current, 'finish', value=row, generation=i + 1, capacity=cap, boot=BOOT, ns=ns)
        c.same(True, 'transition', value=row, next=current)
        for key, changed in [('revision', 17), ('not_before_ns', 0),
                             ('registry_sha256', 'b' * 64), ('history', [])]:
            c.reject('transition', value=row, next=dict(current, **{key: changed}))
        for at in {0: [299, 300], 1: [601], 3: [7500]}.get(i, []):
            target = row['selected']
            check = policy.permission(current, target, ledger.Stamp(BOOT, at * SECOND))
            assert not check['allowed']
            c.reject('prepare', check['reason'], value=current, target=target,
                     reason='cold_memory_capacity', id=uid(80), generation=i + 1,
                     boot=BOOT, ns=at * SECOND)
    return current


def decisions(c):
    complete = transitions(c, False)
    transitions(c, True)
    migrated = policy.historical(complete)
    c.same('light', 'validate', value=migrated)
    assert all(v['execution']['generation'] is None
               for v in migrated['history_bindings'].values())
    for bad in [True, -1, 0.1, 1 << 63]:
        c.reject('validate', value=dict(BASE, revision=bad))
    for key, field in [('version', True), ('pressure_seconds', 0),
                       ('switches_per_hour', 3), ('recover_above_mib', 2049)]:
        c.reject('validate', value=dict(BASE, configuration=dict(
            BASE['configuration'], **{key: field})))
    for key, field in [('revision', ledger.MAX_INTEGER),
                       ('clock', dict(BASE['clock'], monotonic_ns=1))]:
        c.reject('resume', value=dict(BASE, **{key: field}), boot=BOOT, ns=0)
    c.reject('prepare', value=BASE, boot=BOOT, ns=ledger.MAX_INTEGER,
             reason='cold_memory_capacity', target='light', generation=0, id=uid(1))
    pending = policy.prepare(BASE, 'light', 'cold_memory_capacity', uid(8), 10,
                             ledger.Stamp(BOOT, 53))
    migrated = policy.historical(pending)
    migrated['registry_sha256'] = '1' * 64
    migrated['profiles']['light'] = '2' * 64
    finished = policy.finish(migrated, 11, '2' * 64, ledger.Stamp(BOOT, 70))
    c.same(finished, 'finish', value=migrated, boot=BOOT, ns=70,
           generation=11, capacity='2' * 64)
    c.reject('finish', value=migrated, boot=BOOT, ns=70, generation=11,
             capacity=pending['profiles']['light'])
    for part in ['execution', 'registry_sha256', 'profiles']:
        bad = copy.deepcopy(finished)
        bad['history_bindings'][uid(8)][part] = None
        c.reject('validate', value=bad)
    print('PASS v1/v2 transitions, independent budgets, clocks, historical execution')


def memory(c):
    stamp = lambda t: ledger.Stamp(BOOT, t * SECOND)
    pending = policy.prepare(BASE, 'light', 'cold_memory_capacity', uid(8), 10, stamp(1))
    light = policy.finish(pending, 11, pending['profiles']['light'], stamp(2))
    promoting = policy.prepare(light, 'primary', 'sustained_memory_recovery',
                               uid(9), 11, stamp(302))
    low = REGISTRY['qualifications']['light']['startup_required_bytes']
    high = REGISTRY['qualifications']['primary']['startup_required_bytes']
    reserve = 1024
    for available, ready, target, reason in [
            (low + reserve - 1, False, None, 'memory_headroom'),
            (low + reserve, False, 'light', 'cold_memory_capacity'),
            (high + reserve - 1, False, 'light', 'cold_memory_capacity'),
            (high + reserve, True, 'primary', 'qualified_capacity')]:
        c.same(dict(ready=ready, target=target, reason=reason), 'cold',
               value=BASE, bindings=BINDINGS, total=TOTAL, available=available,
               floors=dict(total=0, primary=0, light=0, bootstrap=reserve))
    for v in [BASE, pending, light, promoting]:
        for available in [0, low - 1, low, high, high + 99, TOTAL, TOTAL + 1]:
            for total in [TOTAL, TOTAL + 1]:
                for fault in [False, True]:
                    expected = profile_memory.cold(
                        REGISTRY, v, dict(total_bytes=TOTAL, available_bytes=available),
                        floors={'primary': (total, high + 100), 'light': (total, low + 1)},
                        memory_fault=fault)
                    c.same(expected, 'cold', value=v, bindings=BINDINGS, total=TOTAL,
                           available=available, fault=fault,
                           floors=dict(total=total, primary=high + 100, light=low + 1))
    detector = profile_memory.Detector(REGISTRY, BASE['configuration'])
    for name, free, duration in [('primary', detector.low - 1, 30),
                                 ('light', detector.high, 120)]:
        detector.reset()
        expected, samples = [], []
        def add(at, now, valid=True, available=free):
            snap = dict(state='OPEN', sampled_monotonic=at,
                        available_bytes=available, total_bytes=TOTAL)
            expected.append(detector.assess(name, snap, now * SECOND, ready=valid))
            samples.append(dict(selected=name, valid=valid, now=now * SECOND,
                                at=at * SECOND, free=available, total=TOTAL))
        add(0, 0)
        add(0, 1)
        add(0, 3)
        add(5, 4)
        add(6, 6, False)
        add(7, 7, available=TOTAL + 1)
        add(9, 9)
        add(12, 12)
        add(11, 12)
        add(12, 12, available=detector.low if name == 'primary' else detector.high - 1)
        for i in range(duration + 1):
            add(i + 13, i + 13)
        add(duration + 13, duration + 14)
        assert expected[-2] and not any(expected[:-2]) and not expected[-1]
        c.same(expected, 'assess', value=BASE, samples=samples, bindings=BINDINGS)
    print('PASS cold floors, light fallback and pending promotion, fresh RAM samples')


def journal(c, root, initial):
    state = root / 'fixture'
    state.mkdir(mode=0o700)
    binding = access_store.binding(state, SERVICE)
    profile_store.initialize_bound(binding, initial)
    directory = state / 'profile-selection'
    current = directory / 'policy.json'
    pending = directory / 'policy.pending'
    load = dict(op='load', sequence=1)

    def write(request, expected):
        return c.same(expected, 'write', bindings=BINDINGS, request=request)

    def denied(request=load):
        c.reject('write', bindings=BINDINGS, request=request)

    def stage(raw):
        with pending.open('xb') as file:
            os.fchmod(file.fileno(), 0o600)
            file.write(raw)

    def commit(i, v, proposal):
        return dict(op='commit', sequence=i, request_id=uid(i),
                    expected_revision=v['revision'], candidate=proposal)

    def inspection(v):
        return dict(format=v['format'], selected=v['selected'], revision=v['revision'],
                    pending=v['pending'] is not None, launch_profile=policy.selected_for_launch(v),
                    switches_retained=len(v['history']), receipts=min(128, v['revision']))

    c.same(inspection(initial), 'read', bindings=BINDINGS)
    c.same(initial, 'hold', bindings=BINDINGS)
    c.same(initial['profiles']['primary'], 'capacity', policy=initial, generation=1)
    denied()
    c.same(True, 'release')
    write(load, initial)
    orig = current.read_bytes()
    prepared = policy.prepare(initial, 'light', 'cold_memory_capacity', uid(1), 0,
                              ledger.Stamp(BOOT, 1))
    first = commit(1, initial, prepared)
    # Interrupt a former writer between durable file creation and rename.
    assert profile_store.execute(binding, first) == prepared
    changed = current.read_bytes()
    current.write_bytes(orig)
    stage(changed)
    c.reject('read', bindings=BINDINGS)
    c.reject('hold', bindings=BINDINGS)
    assert pending.read_bytes() == changed and current.read_bytes() == orig
    write(first, prepared)
    assert current.read_bytes() == changed and not pending.exists()
    c.same(inspection(prepared), 'read', bindings=BINDINGS)
    c.same(prepared, 'hold', bindings=BINDINGS)
    c.same(prepared['profiles']['light'], 'capacity', policy=prepared, generation=1)
    c.reject('capacity', policy=prepared, generation=0)
    c.reject('capacity', policy=initial, generation=1)
    # Simulate a writer ignoring advisory locks. Even identical content
    # at a new inode must invalidate the decision before releasing exec.
    stage(changed)
    c.reject('capacity', policy=prepared, generation=1)
    pending.replace(current)
    c.reject('capacity', policy=prepared, generation=1)
    c.same(True, 'release')
    done = policy.finish(prepared, 1, prepared['profiles']['light'], ledger.Stamp(BOOT, 2))
    second = commit(2, prepared, done)
    write(second, done)
    c.same(done, 'hold', bindings=BINDINGS)
    c.reject('capacity', policy=done, generation=1)
    c.same(done['profiles']['light'], 'capacity', policy=done, generation=2)
    c.same(True, 'release')
    assert profile_store.execute(binding, second) == done
    after = current.read_bytes()
    write(first, done)
    denied(dict(second, request_id=uid(1)))
    denied(dict(first, request_id=uid(91)))
    denied(dict(load, sequence=0))
    assert current.read_bytes() == after
    high = policy.prepare(done, 'primary', 'sustained_memory_recovery', uid(3), 4,
                          ledger.Stamp(BOOT, 302 * SECOND))
    write(commit(3, done, high), high)
    c.same(high, 'hold', bindings=BINDINGS)
    low = REGISTRY['qualifications']['light']['startup_required_bytes']
    for available, fault in [(low, False), (TOTAL, True), (TOTAL, False)]:
        decision = profile_memory.cold(
            REGISTRY, high, dict(total_bytes=TOTAL, available_bytes=available),
            floors={}, memory_fault=fault)
        assert decision['ready'] and decision['target'] == (
            'light' if fault or available == low else 'primary')
        c.same(high['profiles'][decision['target']], 'capacity', policy=high,
               generation=5, decision=decision)
        c.reject('capacity', policy=high, generation=4, decision=decision)
    for target, reason, ready in [('primary', 'resume_light', True),
                                  ('light', 'qualified_capacity', True),
                                  ('light', 'resume_light', False),
                                  ('primary', 'memory_unknown', True)]:
        c.reject('capacity', policy=high, generation=5,
                 decision=dict(target=target, reason=reason, ready=ready))
    c.same(True, 'release')
    # A native pending record is recoverable by the original manager too.
    current.write_bytes(changed)
    stage(after)
    assert profile_store.execute(binding, load) == done and current.read_bytes() == after
    current.write_bytes(changed)
    for defect in ['predecessor', 'prefix', 'fingerprint', 'clock', 'torn']:
        nxt = json.loads(after)
        body = nxt['state']
        if defect == 'predecessor':
            nxt['previous_sha256'] = 'a' * 64
        elif defect == 'prefix':
            body['receipts'][0]['request_sha256'] = 'b' * 64
        elif defect == 'fingerprint':
            body['receipts'][-1]['request_sha256'] = 'c' * 64
        elif defect == 'clock':
            body['policy']['clock']['logical_ns'] += 1
            body['receipts'][-1]['policy_sha256'] = ledger.digest(body['policy'])
            body['receipts'][-1]['request_sha256'] = ledger.digest(dict(
                expected_revision=1, policy=body['policy']))
        nxt['sha256'] = ledger.digest(body)
        raw = ledger.canonical(nxt) if defect != 'torn' else after[:-1]
        stage(raw)
        denied()
        assert pending.read_bytes() == raw and current.read_bytes() == changed
        pending.unlink()
    current.write_bytes(after)
    print('PASS', initial['format'], 'two-way recovery, lost replies, damaged pending records')

    with profile_store.open_bound(binding):
        c.reject('read', bindings=BINDINGS)
        c.reject('hold', bindings=BINDINGS)
        denied()
    saved = directory / 'saved'
    for path in [directory / 'writer.lock', current, state / 'profile-selection.json']:
        path.chmod(0o640)
        denied()
        path.chmod(0o600)
        path.rename(saved)
        denied()
        path.symlink_to(saved)
        denied()
        path.unlink()
        os.link(saved, path)
        denied()
        path.unlink()
        saved.rename(path)
    for path in [state, directory]:
        path.chmod(0o750)
        denied()
        path.chmod(0o700)
    for raw in [b'', b'{}', b'{' + after[1:-1] + b',"state":{}}', b'x' * (131072 + 1)]:
        current.write_bytes(raw)
        denied()
    for defect in ['binding', 'policy', 'service', 'receipt-id', 'receipt-order',
                   'receipt-digest', 'receipt-missing', 'profile', 'configuration']:
        head = json.loads(after)
        body = head['state']
        if defect == 'binding':
            head['state_identity'][1] += 1
        elif defect == 'policy':
            body['policy']['history'][0]['target_sha256'] = '4' * 64
        elif defect == 'service':
            head['service_id'] = uid(33)
        elif defect == 'receipt-id':
            body['receipts'][-1]['id'] = body['receipts'][0]['id']
        elif defect == 'receipt-order':
            body['receipts'].reverse()
        elif defect == 'receipt-digest':
            body['receipts'][-1]['policy_sha256'] = '3' * 64
        elif defect == 'receipt-missing':
            body['receipts'].pop()
        elif defect == 'profile':
            body['policy']['profiles']['primary'] = '7' * 64
            body['receipts'][-1]['policy_sha256'] = ledger.digest(body['policy'])
        else:
            body['policy']['configuration']['cooldown_seconds'] += 1
            body['receipts'][-1]['policy_sha256'] = ledger.digest(body['policy'])
        head['sha256'] = ledger.digest(body)
        current.write_bytes(ledger.canonical(head))
        denied()
    current.write_bytes(after)
    write(load, done)
    print('PASS private identity, lock contention, broken envelopes and binding mismatches')

    latest = done
    for i in range(3, 132):
        proposal = policy.resume(latest, ledger.Stamp(BOOT, i + (1 << 54)))
        request = commit(i, latest, proposal)
        if i % 2:
            assert profile_store.execute(binding, request) == proposal
        write(request, proposal)
        latest = proposal
    assert latest['clock']['logical_ns'] == 2
    assert profile_store.execute(binding, load) == latest
    denied(first)
    c.same(inspection(latest), 'read', bindings=BINDINGS)
    ids = [r['id'] for r in json.loads(current.read_bytes())['state']['receipts']]
    assert ids == [uid(i) for i in range(4, 132)]
    print('PASS exact nanoseconds, alternating commits, 128 receipts, evicted request')

    # Use the v28 deployment-only contract to install a synthetic successor.
    # The old request still has a receipt, but no authority for new writes.
    from tools.serve_recovery import profile_migration as migration
    permit = dict(format=migration.FORMAT, from_registry=latest['registry_sha256'],
                  to_registry='c' * 64, profiles=latest['profiles'],
                  from_configuration=latest['configuration'],
                  to_configuration=latest['configuration'], from_identity='a' * 64,
                  to_identity='b' * 64, capabilities_sha256='d' * 64, automatic=False)
    stamp = ledger.Stamp(BOOT, (1 << 54) + 132)
    migrated = migration.candidate(latest, permit, stamp)
    with profile_store.open_bound(binding) as writer:
        writer.contract = migration.AuthorizedContract(permit)
        writer.transact(uid(132), latest['revision'], migrated)
    new = dict(BINDINGS, registry_sha256=permit['to_registry'])
    saved = current.read_bytes()
    assert profile_store.execute(binding, request) == migrated
    c.same(migrated, 'write', bindings=new, request=request)
    conflict = dict(request, candidate=dict(latest, revision=25))
    c.reject('write', 'recovery receipt conflict', bindings=new, request=conflict)
    stale = commit(133, migrated, policy.resume(latest, stamp))
    c.reject('write', 'recovery registry or policy changed', bindings=new, request=stale)
    assert current.read_bytes() == saved and not pending.exists()
    print('PASS migrated receipt replay, changed replay and new stale write rejected')


def main(binary):
    if not __debug__:
        raise RuntimeError('run without optimization to keep comparison assertions')
    for historical in [False, True]:
        with tempfile.TemporaryDirectory(dir=binary.parent) as tmp:
            with subprocess.Popen([binary], cwd=tmp, stdin=subprocess.PIPE,
                                  stdout=subprocess.PIPE, env={'PATH': '/nonexistent'}) as p:
                try:
                    compare = Compare(p)
                    if not historical:
                        decisions(compare)
                        memory(compare)
                    journal(compare, Path(tmp), policy.historical(BASE) if historical else BASE)
                    print('PASS comparisons', compare.matches, 'rejections', compare.denials)
                finally:
                    p.stdin.close()
                assert p.wait(timeout=5) == 0


if __name__ == '__main__':
    main(Path(sys.argv[1]).resolve(strict=True))

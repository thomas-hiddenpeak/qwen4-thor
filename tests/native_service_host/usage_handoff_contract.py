"""Drive actual native model usage IPC in isolated CPU processes on Thor."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))
from managed_usage_contract import SERVICE, SECOND, OWNER, ledger, access_store, store
from tools.serve_gateway import client_policy

COUNTS = dict(fixtures=0, backends=0, unchanged_owners=0, faults=0)


def policy(count=2):
    return dict(version=4, revision=0, fair_queue=True, gateway_token='1' * 64,
                clients=[dict(id=f'client_{n}', max_inflight=2, max_control_inflight=2,
                              max_prompt_tokens=256, max_output_tokens=64,
                              max_body_bytes=65536, max_file_body_bytes=131072,
                              requests_per_minute=1, tokens_per_minute=100)
                         for n in range(count)])


class Session:
    def __init__(self, binary, directory):
        self.root = directory / 'fixture'
        self.root.mkdir(mode=0o700)
        self.path = self.root / 'client-usage/policy.json'
        self.binding = access_store.binding(self.root, SERVICE)
        store.initialize_bound(self.binding)
        self.process = subprocess.Popen(
            [binary], cwd=directory, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.PIPE, env=dict(PATH='/nonexistent', LC_ALL='C'))
        self.count = 0
        COUNTS['fixtures'] += 1

    def call(self, op, **fields):
        self.process.stdin.write(ledger.canonical(dict(fields, op=op)) + b'\n')
        self.process.stdin.flush()
        return json.loads(self.process.stdout.readline())

    def start(self, generation, size=2, service=SERVICE):
        value = policy(size)
        value['gateway_token'] = f'{generation + 100:064x}'
        assert self.call('start', generation=generation, service=service, policy=value)
        self.count += 1
        COUNTS['backends'] += 1
        index = self.count - 1
        assert not self.model(index)['jobs']
        return index

    def attach(self, generation, index, delay=0):
        assert self.call('attach', generation=generation, index=index, delay=delay)

    def state(self):
        return json.loads(self.path.read_bytes())['state']['policy']

    def model(self, index, action='status', batch=False, client='client_0'):
        result = self.call('model', index=index,
                           request=dict(op=action, batch=batch, client=client))
        assert result is not None
        return result

    def step(self, seconds=0):
        result = self.call('step', advance=int(seconds * SECOND))
        assert result is not None
        return result

    def until(self, condition, *, seconds=5):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            result = self.step()
            if condition(result):
                return result
            time.sleep(.006)
        raise AssertionError('handoff deadline')

    def detach(self):
        for _ in range(500):
            if self.call('detach'):
                return
            time.sleep(.004)
        raise AssertionError('handoff worker exit')

    def consume(self, index, batch=False, client='client_0'):
        assert self.model(index, 'reserve', batch, client)['ok']
        assert self.model(index, 'settle', batch)['ok']

    def close(self):
        self.process.stdin.close()
        assert self.process.wait(timeout=6) == 0
        assert not self.process.stderr.read()
        self.process.stdout.close()
        self.process.stderr.close()


def drain(c, *, size=2):
    old = c.start(1, size)
    c.attach(1, old)
    assert not c.call('freeze')
    assert not c.until(lambda r: r['ready'])['exact']
    assert c.model(old)['receipt'] == ledger.digest(None)
    c.consume(old, True)
    assert c.model(old, 'reserve')['ok']
    assert c.call('freeze') and not c.call('freeze')
    result = c.until(lambda r: c.model(old)['frozen'])
    assert not result['sealed'] and not result['ready']
    assert c.state()['phase'] == 'active'
    assert c.model(old, 'settle')['ok']
    assert c.until(lambda r: r['sealed'])['sealed']
    state = c.state()
    assert state['phase'] == 'sealed' and state['revision'] == 2
    frozen = state['snapshot']
    assert frozen['policy_sha256'] == client_policy.digest(policy(size))
    for row in (frozen['clients'][0], frozen['clients'][0]['batch']):
        assert (row['requests'], row['tokens']) == ('1', '5')
    c.detach()
    return old, frozen


def successor(c):
    old, frozen = drain(c, size=64)
    assert len(ledger.canonical(frozen)) > 16384
    new = c.start(2, 64)
    c.attach(2, new, 60 * SECOND)
    assert c.until(lambda r: r['ready'])['exact']
    assert c.model(new)['receipt'] == ledger.digest(frozen)
    for batch in (False, True):
        row = c.model(new, batch=batch)
        assert (row['requests'], row['tokens']) == (1, 5)
        assert not c.model(new, 'reserve', batch)['ok']
        c.consume(new, batch, 'client_1')
    assert c.model(old)['frozen']
    assert c.model(new)['jobs']
    assert c.state()['phase'] == 'active' and c.state()['generation'] == 2
    COUNTS['unchanged_owners'] += 2
    print('PASS 64 clients, multi-frame transfer, busy drain, both quotas and isolated successor')


def interrupted(c):
    first = c.start(1)
    c.attach(1, first)
    c.until(lambda r: r['ready'])
    c.consume(first)
    c.detach()
    new = c.start(2)
    c.attach(2, new, 60 * SECOND)
    c.until(lambda r: c.state()['generation'] == 2)
    assert not c.step(58)['ready'] and not c.model(new)['jobs']
    c.step(3)
    assert not c.until(lambda r: r['ready'])['exact']
    assert c.model(new)['receipt'] == ledger.digest(None)
    c.consume(new)
    c.path.unlink()
    assert c.step(5)['ready'] and not c.model(new, 'reserve')['ok']
    assert not c.path.exists()
    COUNTS['unchanged_owners'] += 1
    print('PASS interrupted predecessor waits for guard, journal loss leaves live quota intact')


def missing(c):
    c.path.unlink()
    other = c.start(2)
    c.attach(2, other, 60 * SECOND)
    c.step()
    assert not c.step(6)['ready'] and not c.model(other)['jobs']
    c.step(55)
    assert not c.until(lambda r: r['ready'])['exact']
    c.consume(other)
    assert not c.model(other, 'reserve')['ok'] and not c.path.exists()
    assert c.call('freeze')
    c.until(lambda r: c.model(other)['frozen'])
    for _ in range(12):
        assert not c.step(.25)['sealed'] and not c.path.exists()
    COUNTS['unchanged_owners'] += 1
    print('PASS missing ledger never reset or reported sealed')


def fault(c, kind):
    old, frozen = drain(c)
    new = c.start(2)
    c.attach(2, new, 60 * SECOND)
    assert c.call('fault', mode=kind)
    result = c.until(lambda r: r['intercepted'] == 1)
    assert not result['ready']
    first = c.model(new)
    assert first['receipt'] == ledger.digest(frozen)
    assert first['requests'] == 1 and first['tokens'] == 5
    if kind == 'silent':
        assert not c.step(2.75)['ready']
        assert not c.step(.25)['ready']
    c.step(61)
    assert c.until(lambda r: r['ready'])['exact']
    assert c.model(new) == first and not c.model(new, 'reserve')['ok']
    assert c.model(old)['frozen']
    assert c.call('fault', mode=kind) and c.call('freeze')
    assert not c.until(lambda r: r['intercepted'] == 1)['sealed']
    assert c.state()['phase'] == 'active'
    if kind == 'silent':
        assert not c.step(2.75)['sealed']
        assert not c.step(.25)['sealed']
    c.step(2)
    c.until(lambda r: r['sealed'])
    assert c.state()['revision'] == 4 and c.state()['phase'] == 'sealed'
    assert c.model(new)['receipt'] == ledger.digest(frozen)
    COUNTS['faults'] += 2
    COUNTS['unchanged_owners'] += 1
    print('PASS unchanged restore receipt and one durable seal after', kind)


def refusal(c):
    _, frozen = drain(c)
    # Exercise a legitimate active/sealed pair written via the old API,
    # with a semantic policy mismatch at the same revision.
    owner = dict(OWNER, boot_id=Path('/proc/sys/kernel/random/boot_id').read_text().strip())
    from tools.serve_recovery import usage_policy
    with store.open_bound(c.binding) as writer:
        prior = writer.head['state']['policy']
        active = usage_policy.begin(prior, 2, owner, time.monotonic_ns())
        writer.transact('f7404707-5947-4646-8418-154c09620fca', 2, active)
        wrong = dict(frozen, policy_sha256='f' * 64, captured_ns=str(time.monotonic_ns()))
        sealed = usage_policy.seal(active, 2, owner, wrong)
        writer.transact('ab0fcf56-3523-4d61-b74d-a2ecef40c6dd', 3, sealed)
    new = c.start(3)
    c.attach(3, new, 60 * SECOND)
    c.until(lambda r: c.state()['generation'] == 3)
    for _ in range(55):
        assert not c.step(.1)['ready'] and not c.model(new)['jobs']
        time.sleep(.006)
    assert not c.step(50)['ready'] and not c.model(new)['receipt']
    c.step(6)
    assert not c.until(lambda r: r['ready'])['exact']
    assert c.model(new)['receipt'] == ledger.digest(None)
    c.consume(new)
    print('PASS explicit policy refusal reaches conservative restore after guard')


def identities(c):
    prior, frozen = drain(c)
    first = c.start(2)
    foreign = c.start(2, service=OWNER['boot_id'])
    original = c.path.read_bytes()
    assert c.call('attach', generation=2, index=first, delay=0, wrong_birth=True) is None
    assert c.call('attach', generation=2, index=foreign, delay=0) is None
    assert c.call('attach', generation=3, index=first, delay=0) is None
    for _ in range(10):
        assert not c.step(1)['ready']
    assert c.path.read_bytes() == original
    assert all(not c.model(i)['jobs'] for i in (first, foreign))
    c.attach(2, first, 60 * SECOND)
    assert c.until(lambda r: r['ready'])['exact']
    assert c.model(first)['receipt'] == ledger.digest(frozen)
    for batch in (False, True):
        row = c.model(first, batch=batch)
        assert (row['requests'], row['tokens']) == (1, 5)
        assert not c.model(first, 'reserve', batch)['ok']
    assert c.model(prior)['frozen'] and not c.model(foreign)['jobs']
    COUNTS['unchanged_owners'] += 1
    c.detach()
    new = c.start(3)
    c.attach(3, new)
    assert c.model(new, 'remove_admin')['ok']
    c.until(lambda r: c.state()['generation'] == 3)
    for _ in range(15):
        assert not c.step(5)['ready'] and not c.model(new)['receipt']
    assert not c.call('freeze')
    c.detach()
    successor = c.start(4)
    c.attach(4, successor)
    c.until(lambda r: r['ready'])
    assert c.model(successor, 'exit')
    assert not c.step()['ready'] and not c.call('freeze')
    print('PASS unchanged journal on identity errors, same-generation recovery, admin loss and death')


if __name__ == '__main__':
    if not __debug__:
        raise RuntimeError('assertions required')
    binary = Path(sys.argv[1]).resolve(strict=True)
    for scenario in (successor, interrupted, missing, 'lost', 'truncated', 'digest', 'silent',
                     refusal, identities):
        with tempfile.TemporaryDirectory(dir=binary.parent) as directory:
            c = Session(binary, Path(directory))
            try:
                fault(c, scenario) if isinstance(scenario, str) else scenario(c)
            finally:
                c.close()
    print('PASS counts', json.dumps(COUNTS, sort_keys=True))

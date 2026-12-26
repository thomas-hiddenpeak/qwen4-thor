"""Exercise the compiled native CLI against isolated registered CPU services."""
from contextlib import contextmanager
import fcntl
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
from deployment_contract import setup
from outer_contract import (BOOT, SERVICE, START, access_store, initialize, ledger,
                            outer_manager, outer_store, policy, request, store,
                            transact, uid)
from tools.serve_recovery import (deployment, journal, outer_instance, outer_reconcile,
                                  outer_runtime, outer_tree, publication_files)
from tools.serve_recovery.test_outer_reconcile import cycle, read_core, read_outer
from tools.serve_recovery.test_runtime import Service

if not __debug__:
    raise SystemExit('Enable assertions')

COUNTS = dict(calls=0, refusals=0, fixtures=0, stops=0, confirmed=0)


def invoke(root, desc, op='status', *, result=0, extra=()):
    args = ['service', 'managed-'+op, '--state', str(root),
            '--package', desc['package'], '--service-id', desc['service_id'],
            '--manifest-sha256', desc['manifest_sha256'], *extra]
    run = subprocess.run([str(BINARY), *args], env={'PATH': '/nonexistent'},
                         stdin=subprocess.DEVNULL, capture_output=True, timeout=12)
    assert run.returncode == result and not run.stderr, (op, run.returncode, run.stderr[:100])
    row = json.loads(run.stdout)
    assert not any(x in run.stdout for x in (b'private', b'/home/', b'boot_id',
                desc['service_id'].encode(), b'gateway_token', b'operator-data'))
    COUNTS['calls'] += 1
    if op == 'stop':
        COUNTS['stops'] += 1
        if not result:
            assert row['cleanup_confirmed'] and row['stop_durable']
            assert row['state'] == 'STOPPED' and not row['live_control']
            COUNTS['confirmed'] += 1
    if result:
        assert row['state'] in ('UNKNOWN', 'DRAINING')
        assert not row['cleanup_confirmed'] and not row['business_ready']
        COUNTS['refusals'] += 1
    return row


@contextmanager
def installed(running=True, outer=True):
    with tempfile.TemporaryDirectory(dir=BASE) as tmp:
        root = Path(tmp)/'fixture'
        if outer:
            binding = initialize(root)
        else:
            with store.Store(root, SERVICE, initialize=True, clock=lambda: START) as writer:
                writer.require_service_contract()
            binding = access_store.binding(root, SERVICE)
        for lock in ('deployment.lock', 'guardian.lock'):
            (root/lock).touch(mode=0o600)
        desc, target, _ = setup(root, binding)
        if outer:
            outer_store.commit_once(binding, 'configure', dict(enabled=True), clock=lambda: START)
        if running:
            with store.Store(root, SERVICE, clock=lambda: START) as writer:
                transact(writer, 'desired', state='RUNNING')
        COUNTS['fixtures'] += 1
        yield root, binding, desc, target


def offline():
    with installed(False) as (root, _, desc, _):
        before = (root/store.STATE).read_bytes()
        status = invoke(root, desc)
        assert status == invoke(root, desc, 'stop')
        assert status['revision'] == 0 and not status['business_ready']
        assert (root/store.STATE).read_bytes() == before
        assert not (root/'outer-runtime.lock').exists()
    with installed() as (root, binding, desc, _):
        previous = read_outer(binding)
        assert invoke(root, desc)['state'] == 'INACTIVE'
        before = read_core(root, SERVICE)
        stopped = invoke(root, desc, 'stop')
        assert stopped['revision'] == before['revision'] + 1
        assert stopped == invoke(root, desc, 'stop') == invoke(root, desc)
        assert read_core(root, SERVICE)['desired'] == 'STOPPED'
        assert read_outer(binding) == previous
    print('PASS idle and running intent, stable registration, idempotent stop')


def incomplete():
    for pending in (False, True):
        with installed() as (root, binding, desc, _):
            if pending:
                args = dict(request(uid(520)), core=read_core(root, SERVICE))
                outer_store.commit_once(binding, 'request', args, clock=lambda: START)
            else:
                with store.Store(root, SERVICE, clock=lambda: START) as writer:
                    cycle(writer, dict(pid=10, start_ticks=42, boot_id=BOOT), leave=True)
            original = read_core(root, SERVICE)
            charge = read_outer(binding)
            answer = invoke(root, desc, 'stop', result=1)
            assert answer['state'] == 'DRAINING' and answer['stop_durable']
            assert answer['reconciliation_required']
            assert invoke(root, desc) == answer
            assert invoke(root, desc, 'stop', result=1) == answer
            after = read_core(root, SERVICE)
            assert after['desired'] == 'STOPPED' and read_outer(binding) == charge
            for key in ('active', 'attempts', 'generations', 'failures', 'quarantine',
                        'not_before', 'circuit_until'):
                assert after[key] == original[key]
    print('PASS retained core grants and outer charges prevent false completion')


def interrupted():
    with installed() as (root, _, desc, _):
        before = (root/store.STATE).read_bytes()
        with store.Store(root, SERVICE, clock=lambda: START) as writer:
            transact(writer, 'desired', state='STOPPED')
        committed = (root/store.STATE).read_bytes()
        (root/store.STATE).rename(root/store.PENDING)
        (root/store.STATE).write_bytes(before)
        (root/store.STATE).chmod(0o600)
        invoke(root, desc, result=1)
        assert (root/store.STATE).read_bytes() == before
        assert (root/store.PENDING).read_bytes() == committed
        invoke(root, desc, 'stop')
        assert (root/store.STATE).read_bytes() == committed
        assert not (root/store.PENDING).exists()
    print('PASS interrupted stop recovered exactly once, status is read only')
    with installed() as (root, _, desc, _):
        prior = json.loads((root/store.STATE).read_bytes())
        with store.Store(root, SERVICE, clock=lambda: START) as writer:
            transact(writer, 'desired', state='STOPPED')
        candidate = json.loads((root/store.STATE).read_bytes())
        for name, envelope in ((store.STATE, prior), (store.PENDING, candidate)):
            del envelope['service_contract']
            (root/name).write_bytes(ledger.canonical(envelope))
            (root/name).chmod(0o600)
        invoke(root, desc, 'stop', result=1)
        assert (root/store.PENDING).exists(), 'unfenced pending write was promoted'
        assert json.loads((root/store.STATE).read_bytes()) == prior
        assert json.loads((root/store.PENDING).read_bytes()) == candidate
    print('PASS absent v2 fence cannot promote a pending write')


def refusals():
    with installed() as (root, _, desc, target):
        original = (root/store.STATE).read_bytes()
        for diff in (dict(service_id=uid(208)), dict(manifest_sha256='7'*64),
                     dict(package=str(target))):
            invoke(root, dict(desc, **diff), 'stop', result=1)
        for extra in (('--service-id', SERVICE), ('--model-dir', str(target)),
                      ('--outer', 'required')):
            invoke(root, desc, 'stop', result=1, extra=extra)
        for name in ('guardian.lock', 'deployment.lock', 'publication.lock', store.LOCK,
                     'outer-recovery/writer.lock', 'service-deployment/writer.lock',
                     'service-publication/writer.lock'):
            with (root/name).open('rb') as fd:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                invoke(root, desc, result=1)
                invoke(root, desc, 'stop', result=1)
        with (root/'outer-runtime.lock').open('xb') as fd:
            os.fchmod(fd.fileno(), 0o600)
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            invoke(root, desc, 'stop', result=1)
        (root/'guardian.lock').chmod(0o644)
        invoke(root, desc, 'stop', result=1)
        (root/'guardian.lock').chmod(0o600)
        (target/'service.acceptance.json').write_text('{}')
        invoke(root, desc, 'stop', result=1)
        assert (root/store.STATE).read_bytes() == original
    print('PASS invalid selection, unexpected arguments, busy locks and changed evidence')


def direct():
    with installed(outer=False) as (root, _, desc, _):
        before = (root/store.STATE).read_bytes()
        status = invoke(root, desc)
        assert status['state'] == 'INACTIVE' and 'outer_revision' not in status
        for name in ('outer-initialization.json', 'outer-initialization.pending',
                     'outer-recovery.json', 'outer-recovery.json.pending',
                     'outer-recovery', 'outer-runtime.lock', 'outer-management.lock'):
            path = root/name
            if name == 'outer-recovery':
                path.mkdir(mode=0o700)
            else:
                path.touch(mode=0o600)
            invoke(root, desc, result=1)
            invoke(root, desc, 'stop', result=1)
            assert (root/store.STATE).read_bytes() == before
            if path.is_dir():
                path.rmdir()
            else:
                path.unlink()
        stopped = invoke(root, desc, 'stop')
        assert invoke(root, desc) == stopped
        assert not list(root.glob('outer-*'))
    print('PASS direct v2 stop without outer initialization, partial history refused')


def guardian(outer):
    service = Service(BASE, models=True, gateway=True,
                      recovery_fixture=lambda writer: writer.require_service_contract())
    COUNTS['fixtures'] += 1
    try:
        live = service.wait(lambda row: row['business_ready'])
        root, sid = service.directory, service.service_id
        binding = access_store.binding(root, sid)
        if outer:
            initial = policy.initial(sid, store.stamp())
            outer_store.initialize_bound(binding, initial)
            outer_manager.write_intent(root, dict(format=outer_manager.FORMAT, binding=binding,
                                        initial=initial, phase='complete'))
        (root/'deployment.lock').touch(mode=0o600)
        desc, _, _ = setup(root, binding)
        status = invoke(root, desc)
        assert status['business_ready'] and status['live_control']
        assert status['owner'] == 'guardian' and status['owner_pid'] == live['guardian_pid']
        invoke(root, desc, 'stop')
        assert service.process.wait(timeout=2) == 0
        service.assert_lease_free()
        assert not any(service.persistent()['active'].values())
        assert invoke(root, desc)['state'] == 'STOPPED'
        assert (root/'outer-recovery').exists() == outer
    finally:
        service.close()
    print('PASS live compatibility Guardian, CPU model and gateway, outer initialized', outer)


def attached(runtime):
    root = runtime.state
    tools = Path(__file__).resolve().parents[2]/'tools/serve_recovery'
    lease = root/'cpu-only.lock'
    with outer_tree.Tree() as tree, lease.open('xb+') as fd, (root/'log').open('wb') as log:
        runtime.tree = tree
        os.fchmod(fd.fileno(), 0o600)
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        config = dict(version=5, directory=str(root), service_id=runtime.desc['service_id'],
            python=sys.executable, journal=str(tools/'journal.py'), usage_handoff=False,
            controller=[sys.executable, '-IB', str(tools/'fixture_controller.py'),
                        '--model-fixture', str(root), '--bind-model'],
            gateway=[sys.executable, '-IB', str(tools/'fixture_gateway.py')],
            lease_path=str(lease), lease_fd=fd.fileno(), outer_instance_fd=runtime.instance.fd,
            version_recovery=None, cold_admission=None, quota_enforced=False,
            resource_mode='process', require_hard_memory_limit=False,
            term_ms=100, kill_ms=200, heartbeat_ms=1000, critical_memory_mib=64,
            launch=dict(mode='foreground', parent_pid=os.getpid(), startup_fd=0,
                        parent_start_ticks=journal.process_start(os.getpid()), timeout_ms=30000))
        path = root/'cpu.json'
        path.write_text(json.dumps(config))
        path.chmod(0o600)
        cmd = [os.environ['Q4T_GUARDIAN_BINARY'], '--config', str(path), '--resume']
        child = runtime.dispatch(cmd, pass_fds=(fd.fileno(),), stdio=log)
        assert child is not None
        fd.close()
        try:
            ready = False
            deadline = time.monotonic()+12
            while tree.poll() is None:
                runtime.tick()
                assert time.monotonic() < deadline
                if not ready and runtime.status()['business_ready']:
                    ready = True
                    print('ready', flush=True)
                time.sleep(.01)
            assert ready and runtime.stop_requested and not child.returncode
        finally:
            if child.poll() is None:
                child.terminate()
                child.wait(timeout=3)
            tree.drain(term_seconds=.2, kill_seconds=1)
        # setup() creates two tiny synthetic manifests, with no installed
        # model or deployable programs. Only the reference runtime's bundle
        # readers use this adapter. Its original publication, acceptance,
        # tree, core and charge checks and the compiled CLI run unchanged.
        def fixture_manifest(directory, expected):
            directory = Path(directory)
            assert directory in (runtime.package, runtime.package/'engine')
            data = (directory/'manifest.json').read_bytes()
            assert hashlib.sha256(data).hexdigest() == expected
            row = json.loads(data)
            for name, sha in row.get('files', {}).items():
                assert hashlib.sha256((directory/name).read_bytes()).hexdigest() == sha
            return row

        with mock.patch.object(publication_files.bundle, 'verify', fixture_manifest), \
                mock.patch.object(publication_files.engine, 'verify', fixture_manifest):
            outer_reconcile.continuous(runtime.instance, tree)
        runtime.stop_core()
        assert runtime.stop_durable


def communication(runtime, mode):
    requests = []

    def handler(op):
        requests.append(op)
        if mode == 'protected':
            return dict(runtime.client(op), state='PROTECTED', stop_requested=True)
        if mode == 'self_report':
            return dict(runtime.client(op), state='STOPPED', stop_durable=True,
                        cleanup_confirmed=True)
        if mode == 'malformed':
            return dict(outer_supervised=True)
        if op == 'stop':
            if mode == 'lost_after':
                runtime.client(op)
            raise OSError('lost reply')
        return dict(runtime.client(op), secret='operator-data')

    runtime.server.handler = handler
    print('ready', flush=True)
    deadline = time.monotonic()+6
    while not (runtime.state/'done').exists():
        runtime.server.tick()
        assert time.monotonic() < deadline
        time.sleep(.005)
    (runtime.state/'ops').write_text(json.dumps(requests))


def owner(root, mode='waiting'):
    desc = deployment.read_descriptor(root)
    sid = desc['service_id']
    with deployment.claim(root, shared=True), deployment.claim(root, name='outer-runtime.lock'):
        with outer_instance.Instance(root, sid) as instance:
            runtime = outer_runtime.Runtime(root, Path(desc['package']), desc['manifest_sha256'],
                        {}, desc, access_store.binding(root, sid))
            try:
                runtime.instance = instance
                if mode == 'attached':
                    return attached(runtime)
                runtime.phase = 'WAITING'
                if mode != 'waiting':
                    return communication(runtime, mode)
                runtime.cleaned = True
                print('ready', flush=True)
                end = time.monotonic()+8
                while not runtime.stop_requested:
                    assert time.monotonic() < end
                    runtime.server.tick()
                    time.sleep(.005)
                assert runtime.stop_durable
            finally:
                runtime.close()


def waiting():
    with installed() as (root, binding, desc, _):
        with subprocess.Popen([sys.executable, '-IB', __file__, '--owner', str(root)],
                              stdin=subprocess.DEVNULL, stdout=subprocess.PIPE) as proc:
            assert proc.stdout.readline() == b'ready\n'
            status = invoke(root, desc)
            assert status['owner_pid'] == proc.pid and status['owner'] == 'outer'
            assert status['state'] == 'WAITING' and not status['cleanup_confirmed']
            with installed() as (other, _, duplicate, _):
                with deployment.claim(other, name='outer-runtime.lock'), \
                        deployment.claim(other, name='guardian.lock'):
                    invoke(other, duplicate, 'stop', result=1)
                    assert read_core(other, SERVICE)['desired'] == 'RUNNING'
                assert invoke(root, desc) == status
            invoke(root, desc, 'stop')
            assert proc.wait(timeout=2) == 0
        assert read_outer(binding)['total'] == 0
        assert read_core(root, SERVICE)['desired'] == 'STOPPED'
    print('PASS live original outer server and stop handler between roots')


def supervised():
    for mode in ('attached', 'self_report', 'protected', 'malformed', 'lost_before', 'lost_after'):
        with installed() as (root, binding, desc, _):
            cmd = [sys.executable, '-IB', __file__, '--owner', str(root), mode]
            with subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE) as proc:
                assert proc.stdout.readline() == b'ready\n'
                if mode == 'attached':
                    status = invoke(root, desc)
                    assert status['owner_pid'] == proc.pid and status['owner'] == 'outer'
                    assert status['business_ready'] and status['live_control']
                    invoke(root, desc, 'stop')
                else:
                    try:
                        if mode == 'protected':
                            row = invoke(root, desc)
                            assert row['state'] == 'PROTECTED' and row['stop_requested']
                            assert not row['business_ready'] and not row['cleanup_confirmed']
                        elif mode == 'self_report':
                            row = invoke(root, desc)
                            assert row['state'] == 'DRAINING' and not row['stop_durable'], row
                            assert row['reported_stop_durable'] and not row['cleanup_confirmed']
                        else:
                            invoke(root, desc, 'stop', result=1)
                        assert proc.poll() is None
                    finally:
                        (root/'done').touch()
                assert proc.wait(timeout=3) == 0
            if mode != 'attached':
                ops = json.loads((root/'ops').read_text())
                assert ops == (['status'] if mode in ('self_report', 'protected', 'malformed') else ['status', 'stop']), ops
            policy = read_outer(binding)
            assert policy['total'] == int(mode == 'attached') and policy['pending'] is None
            stopped = mode in ('attached', 'lost_after')
            assert read_core(root, SERVICE)['desired'] == ('STOPPED' if stopped else 'RUNNING')
            assert invoke(root, desc)['stop_durable'] == stopped
    print('PASS original outer owner with a live Guardian, charge preserved and tree drained')
    print('PASS cached online stop report cannot prove a durable stop')
    print('PASS malformed status and lost stop replies on both sides of durable commit')


if __name__ == '__main__':
    if sys.argv[1] == '--owner':
        owner(Path(sys.argv[2]), *sys.argv[3:])
    else:
        BINARY, BASE = (Path(v).resolve(strict=True) for v in sys.argv[1:])
        offline()
        incomplete()
        interrupted()
        refusals()
        waiting()
        direct()
        guardian(False)
        guardian(True)
        supervised()
        print('PASS counts', json.dumps(COUNTS, sort_keys=True))

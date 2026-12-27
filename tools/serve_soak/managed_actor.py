"""Drive one unmodified managed controller in a disposable private state."""
import json
import os
from pathlib import Path
import signal
import socket
import subprocess
import time
import uuid

from tools.examples.chat_client import load_json
from tools.serve_recovery import child, control, journal
from tools.serve_service import package as engine
from tools.serve_soak import managed_plan as binding
from tools.serve_soak import native_stage
from tools.serve_soak.native_contract import require
from tools.serve_soak.native_stage import save


def arguments(plan):
    return binding.identity(Path(plan['output'])/'state', plan['service_id'],
                            plan['package']['package'], plan['package']['manifest_sha256'])


def ports_free(policy):
    for name in ('listen_port', 'upstream_port', 'upstream_operations_port'):
        with socket.socket() as sock:
            sock.settimeout(.75)
            require(sock.connect_ex(('127.0.0.1', policy[name])) != 0,
                    'private service port is still in use')


def admit(package, out):
    profile = binding.read(package/'profile-primary.json')
    required = profile['startup_memory']['required_bytes']
    floor = required + 512 * 1024**2
    began = time.monotonic()
    consecutive = 0
    with (out/'admission.jsonl').open('x') as log:
        while consecutive < 4:
            elapsed = time.monotonic() - began
            require(elapsed < 120, 'regular capacity admission timeout')
            free = next(int(s.split()[1])*1024 for s in
                        Path('/proc/meminfo').read_text().splitlines()
                        if s.startswith('MemAvailable:'))
            print(json.dumps(dict(elapsed=elapsed, available=free, threshold=floor)),
                  file=log, flush=True)
            consecutive = consecutive+1 if free >= floor else 0
            time.sleep(1)


class ManagedStage(native_stage.Stage):
    def __init__(self, plan, path, digest):
        # Reuse the HTTP workload and observers only. No packaged interpreter,
        # controller injection or private copy of the deployed service state.
        self.plan, self.plan_path, self.digest = plan, path, digest
        self.engine, self.child, self.control, self.journal = engine, child, control, journal
        self.package = Path(plan['package']['package'])
        self.scope = path.parent/'state'
        self.output = path.parent/'execution'
        self.started = time.monotonic()
        self.lease = int(os.environ['Q4T_MANAGED_LEASE_FD'])
        self.manifest = binding.read(self.package/'manifest.json')
        self.lock_path = self.manifest['lock_path']
        child.verify_lease(self.lease, self.lock_path)
        self.output.mkdir(mode=0o700)
        self.budget = native_stage.Budget(self.output, initialize=True, limits=plan['limits'])
        self.policy = binding.read(self.package/'gateway-policy.json')
        self.keys = {c['id']: c['api_key'] for c in self.policy['clients']}
        self.port = self.policy['listen_port']
        self.service_id = plan['service_id']
        self.process = self.first = None
        self.observed, self.identifiers = set(), set()
        self.models, self.quota_deadlines = {}, {}
        self.command = [self.package/'bin/q4t', 'service']
        self.options = dict(env={'PATH': '/nonexistent', 'Q4T_MANAGED_LEASE_FD': str(self.lease)},
                            pass_fds=(self.lease,), stdin=subprocess.DEVNULL)

    def operation(self, op, *args):
        self.budget.reserve('controls', op)
        child.verify_lease(self.lease, self.lock_path)
        result = subprocess.run([*self.command, op, *arguments(self.plan), *args],
                                capture_output=True, timeout=45, **self.options)
        if result.returncode or result.stderr:
            (self.output/(op+'.error')).write_bytes(result.stdout+result.stderr)
            raise RuntimeError(op+' failed')
        value = load_json(result.stdout)
        save(self.output/(op+'.json'), value)
        return value

    def start(self):
        ports_free(self.policy)
        root = self.scope.parent/'private-default'
        for p in (self.scope, root):
            p.mkdir(mode=0o700)
        model = ['--model-dir', binding.read(self.package/'engine/manifest.json')['model_dir']]
        self.operation('managed-init', *model, '--request-id', str(uuid.uuid4()))
        # The approved production releases refer to another service ID.
        # This bootstrap fixture cannot qualify a pair or authorize deployment.
        receipt = self.plan['package']
        decision, release = [root.parent/('fixture-'+n+'.json') for n in ('decision', 'release')]
        label = 'PRIVATE_SOAK_ONLY'
        common = dict(synthetic_fixture=True, deployment_authorized=False,
                      acceptance='ACCEPT_'+label, manifest_sha256=receipt['manifest_sha256'],
                      engine_binary_sha256=self.plan['managed']['publication']['engine'])
        save(decision, dict(common, status='PASS_'+label, scope='isolated validation only'))
        save(release, dict(common, version=1, package=str(self.package), service_id=self.service_id,
            state=str(self.scope), profile=self.manifest['profile'], recovery_accepted=True,
            engine_release_sha256=binding.sha(self.package/'engine/q4t.release.json'),
            acceptance_record=str(decision), acceptance_sha256=binding.sha(decision)))
        published = self.operation('managed-publish', *model, '--request-id', str(uuid.uuid4()),
            '--expected-revision', '0', '--root', root,
            '--expected-manifest-sha256', receipt['manifest_sha256'], '--release', release,
            '--release-sha256', binding.sha(release))
        require(published['revision'] == 2 and published['desired'] == 'STOPPED' and
                not published['model_actions'] and (root/'service').resolve() == self.package,
                'private validation fixture was not published cleanly')
        before = self.operation('managed-status')
        save(self.output/'before.json', before)
        binding.stopped(before)
        require(before['charged_total'] == 0, 'expected fresh private recovery state')
        admit(self.package, self.output)
        self.budget.reserve('starts', 'native-soak-model')
        self.budget.reserve('chats', 'native-soak-self-check')
        with (self.output/'service.log').open('xb') as log:
            self.process = subprocess.Popen([*self.command, 'managed-run', *arguments(self.plan),
                *model, '--lease', self.lock_path, '--expected-revision', str(before['revision']),
                '--expected-outer-revision', str(before['outer_revision'])],
                stdout=log, stderr=log, **self.options)
        owner = dict(pid=self.process.pid, ticks=journal.process_start(self.process.pid),
                     service_id=self.service_id, net=os.stat('/proc/self/ns/net').st_ino)
        save(self.output/'owner.json', owner)

    def sample(self):
        row = super().sample()
        require(row['model_generation'] <= 1 and not row['cold_probe_used'] and
                row['probe_used_for_generation'] == 0 and
                row['outer_owner_pid'] == self.process.pid, 'unexpected recovery action')
        for role in ('guardian', 'journal', 'controller', 'gateway', 'model'):
            if row[role+'_pid']:
                self.observed.add((row[role+'_pid'], row[role+'_start_ticks']))
        return row

    def wait(self, predicate, seconds=360):
        row = super().wait(predicate, seconds)
        pid = row['model_pid']
        require(row['gateway_bound_model'] == 1 and
                row['model_binary_sha256'] == self.plan['managed']['publication']['engine']
                == binding.sha(Path(f'/proc/{pid}/exe')) and
                os.path.samefile(f'/proc/{pid}/ns/net', '/proc/self/ns/net'),
                'private model identity or namespace changed')
        self.metrics('generation-check', 1)
        return row

    def stop(self):
        if self.process is None:
            return
        try:
            stop = self.operation('managed-stop')
            binding.stopped(stop)
            require(self.process.wait(timeout=25) == 0, 'controller did not exit normally')
        finally:
            if self.process.poll() is None:
                self.process.terminate()
                try:
                    self.process.wait(timeout=25)
                except subprocess.TimeoutExpired:
                    self.process.kill()
                    self.process.wait(timeout=15)
        after = self.operation('managed-status')
        binding.stopped(after)
        ports_free(self.policy)
        for pid, ticks in self.observed:
            try:
                require(journal.process_start(pid) != ticks, 'owned process survived stop')
            except FileNotFoundError:
                pass
        save(self.output/'stopped-ledger.json', binding.read(self.scope/'ledger.json')['state'])
        for name in ('outer-recovery', 'client-usage'):
            save(self.output/(name+'.json'),
                 binding.read(self.scope/name/'policy.json')['state']['policy'])
        save(self.output/'cleanup.json', dict(service_id=self.service_id, ports_released=True,
             processes_gone=True, returncode=self.process.returncode, owner=self.process.pid))

    def run(self):
        def interrupt(*args):
            raise InterruptedError('managed validation stopped')
        signal.signal(signal.SIGTERM, interrupt)
        failure = cleanup = None
        try:
            self.start()
            self.exercise()
        except BaseException as exc:
            failure = repr(exc)
            raise
        finally:
            signal.signal(signal.SIGTERM, signal.SIG_IGN)
            try:
                self.stop()
                binding.check(self.plan_path, self.digest)
                child.verify_lease(self.lease, self.lock_path)
            except BaseException as exc:
                cleanup = repr(exc)
                raise
            finally:
                save(self.output/'result.json', dict(
                    status='FAILED' if failure or cleanup else 'PASS_BOUNDED_RECOVERY_BUSINESS',
                    failure=failure, cleanup_failure=cleanup, seconds=time.monotonic()-self.started,
                    models=self.models, budget=binding.read(self.output/'counts.json'),
                    package=self.plan['package'], source_commit=self.plan['source_commit']))
        return 0

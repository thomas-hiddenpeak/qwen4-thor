"""CPU-only production-controller dependencies and public service contracts."""
import contextlib
import fcntl
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import time
import unittest
import uuid
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from tools.serve_recovery import controller, core_http as http, jobs, ledger, monitor, ownership, policy, service, store


class Clock:
    def __init__(self):
        self.now = 10.0
    def __call__(self):
        return self.now


class FakeJob:
    def __init__(self, request, result, reason=None):
        self.output = (ledger.canonical(dict(request_id=request, event='result', **result))+b'\n'
                       if result else b'')
        self.process = mock.Mock(pid=123, returncode=0 if result and result['status'] == 'OK' else -9)
        self.process.poll.return_value = self.process.returncode
        self.reason = reason
        self.unreaped = False
        self.done = True
        self.closed = False
    def tick(self):
        return self.done
    def close(self):
        self.closed = True
    def kill(self, reason):
        self.reason = reason


class MonitorTests(unittest.TestCase):
    def setUp(self):
        self.clock = Clock()
        self.jobs = []
        self.result = dict(status='OK', device_count=1, pids=[], error=None, shutdown_error=None)
        self.reason = None
        def factory(command, **_kwargs):
            self.assertTrue(not self.jobs or self.jobs[-1].closed)
            job = FakeJob(command[-1], self.result, self.reason)
            self.jobs.append(job)
            return job
        self.monitor = monitor.Monitor(50, factory=factory, clock=self.clock)

    def query(self):
        self.monitor.tick()
        self.monitor.tick(allow_query=False)

    def test_success_is_fresh_and_empty_is_only_from_valid_query(self):
        self.query()
        self.assertEqual(self.monitor.visibility, 'AVAILABLE')
        self.assertEqual(self.monitor.pids, [])
        self.assertEqual(self.monitor.successes, 1)
        self.monitor.refresh_after_cleanup()
        self.assertEqual(self.monitor.visibility, 'UNKNOWN')
        self.assertIsNone(self.monitor.pids)

    def test_timeout_backoff_then_single_half_open_query(self):
        self.result, self.reason = None, 'timeout'
        for delay in (5, 10, 20, 40, 60, 300, 300):
            self.query()
            self.assertEqual(self.monitor.visibility, 'UNKNOWN')
            self.assertIsNone(self.monitor.pids)
            self.assertEqual(self.monitor.next_at-self.clock.now, delay)
            count = len(self.jobs)
            self.monitor.tick()
            self.assertEqual(len(self.jobs), count)
            self.clock.now = self.monitor.next_at
        self.assertTrue(self.monitor.half_open)
        self.result, self.reason = dict(status='OK', device_count=1, pids=[], error=None), None
        self.query()
        self.assertEqual(self.monitor.visibility, 'AVAILABLE')
        self.assertEqual(self.monitor.failures, 7)
        self.assertFalse(self.monitor.half_open)

    def test_collector_exception_does_not_become_empty_or_model_action(self):
        self.monitor.factory = mock.Mock(side_effect=OSError('collector failed'))
        self.monitor.tick()
        self.assertFalse(self.monitor.fatal)
        self.assertIsNone(self.monitor.pids)
        self.assertIsNone(self.monitor.next_at)
        self.monitor.tick()
        self.monitor.factory.assert_called_once()

    def test_unreaped_worker_blocks_replacement_until_actual_reap(self):
        self.monitor.tick()
        job = self.jobs[-1]
        job.unreaped, job.done = True, False
        job.process.poll.return_value = None
        job.process.returncode = None
        for _ in range(3):
            self.clock.now += 600
            self.monitor.tick()
        self.assertEqual(len(self.jobs), 1)
        self.assertFalse(job.closed)
        self.assertEqual(self.monitor.category, 'WORKER_UNREAPED')
        job.unreaped, job.done, job.reason = False, True, 'timeout'
        job.process.poll.return_value = -9
        job.process.returncode = -9
        self.monitor.tick(allow_query=False)
        self.assertTrue(job.closed)
        self.assertIsNone(self.monitor.job)

    def test_fatal_event_is_preserved_before_shutdown_or_timeout(self):
        self.monitor.tick()
        job = self.jobs[-1]
        job.output = ledger.canonical(dict(request_id=self.monitor.request_id, event='failure',
            error=dict(type='NVMLError', message='device lost', nvml_code=15)))+b'\n'
        job.done = False
        self.monitor.tick()
        self.assertTrue(self.monitor.fatal)
        self.assertEqual(self.monitor.decision.nvml_code, 15)
        job.done, job.reason = True, 'timeout'
        self.monitor.tick()
        self.assertTrue(self.monitor.fatal)
        self.assertEqual(len(self.jobs), 1)

    def test_protocol_corruption_and_wrong_worker_are_not_success(self):
        for raw in (b'{', b'{"status":"OK"}\n',
                    ledger.canonical(dict(request_id='wrong', event='result', **self.result))+b'\n'):
            result = monitor.decode(raw, 'right', 0)
            self.assertNotEqual(monitor.nvml_policy.classify(result).category, 'OK')

    def test_malformed_prefix_or_excess_events_cannot_hide_later_device_failure(self):
        def event(code):
            return ledger.canonical(dict(request_id='owned', event='failure',
                error=dict(type='NVMLError', message='failure', nvml_code=code)))+b'\n'
        for prefix in (b'{broken\n', event(10)*3):
            result = monitor.decode(prefix+event(15), 'owned', -9, 'timeout')
            self.assertEqual(monitor.nvml_policy.classify(result).action, 'fatal')

    def test_cleanup_refresh_does_not_erase_failed_query_backoff(self):
        self.result, self.reason = None, 'timeout'
        self.query()
        when = self.monitor.next_at
        self.monitor.refresh_after_cleanup()
        self.assertEqual(self.monitor.next_at, when)
        self.assertEqual(self.monitor.failures, 1)


class JobTests(unittest.TestCase):
    def setUp(self):
        base = Path(os.environ.get('Q4T_TEST_OUTPUT_DIR', ROOT/'build/recovery-production'))
        base.mkdir(parents=True, exist_ok=True)
        self.temp = tempfile.TemporaryDirectory(dir=base)
        self.fd = os.open(Path(self.temp.name)/'private-cpu-lock', os.O_CREAT | os.O_EXCL | os.O_RDWR, 0o600)
        fcntl.flock(self.fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        self.job = None

    def tearDown(self):
        if self.job is not None:
            self.job.kill('test_cleanup')
            jobs.finish(self.job, lambda: False, timeout=2)
        os.close(self.fd)
        self.temp.cleanup()

    def start(self, code, timeout=1, maximum=65536):
        self.job = jobs.Job([sys.executable, '-B', '-c', code, str(self.fd)],
                            lease_fd=self.fd, timeout=timeout, maximum=maximum)

    def finish(self):
        result = jobs.finish(self.job, lambda: False, timeout=3)
        self.assertIsNotNone(result)
        self.job = None
        return result

    def test_cpu_exec_inherits_continuous_lease_without_reacquiring(self):
        self.start('import pathlib,sys; print("FLOCK" in pathlib.Path("/proc/self/fdinfo/"+sys.argv[1]).read_text())')
        self.assertEqual(self.finish()['output'], b'True\n')

    def test_job_timeout_kills_and_reaps_only_owned_child(self):
        self.start('import time; time.sleep(20)', timeout=0.1)
        pid = self.job.process.pid
        result = self.finish()
        self.assertEqual(result['reason'], 'timeout')
        self.assertFalse(Path(f'/proc/{pid}').exists())

    def test_job_output_bound_is_enforced_without_unbounded_capture(self):
        self.start('import os; os.write(1,b"x"*1000000)', maximum=4096)
        result = self.finish()
        self.assertEqual(result['reason'], 'output_limit')
        self.assertEqual(len(result['output']), 4096)

    def test_completed_writer_still_has_to_respect_the_output_limit(self):
        for reply, reason in ((b'17\n', None), (b'17\n18\n', 'output_limit')):
            with self.subTest(reply=reply):
                self.start('import os; os.write(1, '+repr(reply)+')', maximum=3)
                self.assertEqual(self.job.process.wait(timeout=3), 0)
                with mock.patch.object(jobs.signal, 'pidfd_send_signal') as signal_child:
                    result = self.finish()
                self.assertEqual(result, dict(returncode=0, reason=reason, output=b'17\n'))
                signal_child.assert_not_called()

    def start_reply(self, encoded, extra, **kwargs):
        kwargs['maximum'] = len(encoded)
        self.job = jobs.Job([sys.executable, '-B', '-c',
                             'import os; os.write(1, '+repr(encoded+extra)+')'], **kwargs)
        return self.job

    def drain_exited_worker(self, observer):
        observer.tick()
        self.assertEqual(self.job.process.wait(timeout=3), 0)
        observer.tick(allow_query=False)
        observer.tick(allow_query=False)
        self.assertIsNone(observer.job)
        self.assertIsNone(self.job.fd)
        self.job = None

    def test_monitor_classifies_completed_oversize_replies(self):
        for fatal in (False, True):
            with self.subTest(fatal=fatal):
                def worker(command, **kwargs):
                    if fatal:
                        result = dict(event='failure', error=dict(
                            type='NVMLError', message='device lost', nvml_code=15))
                    else:
                        result = dict(event='result', status='OK', device_count=1,
                                      pids=[], error=None, shutdown_error=None)
                    result['request_id'] = command[-1]
                    return self.start_reply(ledger.canonical(result)+b'\n', b'\n', **kwargs)

                observer = monitor.Monitor(self.fd, factory=worker, clock=Clock())
                self.drain_exited_worker(observer)
                self.assertEqual(observer.visibility, 'UNKNOWN')
                self.assertIsNone(observer.pids)
                self.assertEqual(observer.successes, 0)
                self.assertFalse(observer.can_start())
                self.assertEqual(observer.fatal, fatal)
                self.assertEqual(observer.category, 'DEVICE_FAILURE' if fatal else 'PROTOCOL_ERROR')

    def test_resource_sample_retries_after_completed_oversize_reply(self):
        from tools.serve_recovery import resource_client
        from tools.serve_recovery.test_resource_memory import observed
        clock = Clock()
        binding = dict(directory=self.temp.name, publication=dict(phase='ready',
            admission_enabled=True, device_authorized=False, model_actions=False,
            service_id=str(uuid.uuid4()), domain_id=str(uuid.uuid4()), runtime_uid=1000))
        extra = b'\n'

        def worker(command, **kwargs):
            self.assertEqual(json.loads(command[-1]), binding)
            sample = observed(int(clock()), binding_sha256=ledger.digest(binding))
            return self.start_reply(ledger.canonical(sample), extra, **kwargs)

        observer = resource_client.Observer(binding, self.fd,
            worker=dict(path='/cpu-collector', sha256='a'*64), factory=worker, clock=clock)
        self.drain_exited_worker(observer)
        self.assertEqual(observer.reason, 'resource_observation_unavailable')
        self.assertIsNone(observer.snapshot())
        clock.now += 4
        observer.tick()
        self.assertIsNone(observer.job)
        clock.now += 1
        extra = b''
        self.drain_exited_worker(observer)
        self.assertIsNone(observer.reason)
        self.assertEqual(observer.snapshot(), observed(int(clock()), binding_sha256=ledger.digest(binding)))

    def test_pin_failure_retains_worker_slot_until_actual_reap(self):
        with mock.patch.object(jobs.os, 'pidfd_open', side_effect=OSError('pin unavailable')):
            self.start('import time; time.sleep(20)')
        pid = self.job.process.pid
        result = self.finish()
        self.assertEqual(result['reason'], 'setup_failed')
        self.assertFalse(Path(f'/proc/{pid}').exists())


class ControllerTests(unittest.TestCase):
    def test_controller_reuses_only_verified_history_until_its_exit(self):
        from tools.serve_recovery import profile_evidence, profile_live_reuse

        history = {'profile': 'primary', 'history': ['issued']}
        def initialize(config, channel):
            profile_evidence._validate_live_record(history)
            actor = mock.Mock()
            actor.run.side_effect = lambda: profile_evidence._validate_live_record(history)
            return actor

        with contextlib.ExitStack() as stack:
            stack.enter_context(mock.patch.object(sys, 'argv', ['controller', '--config', 'unused']))
            stack.enter_context(mock.patch.object(controller.os, 'umask'))
            stack.enter_context(mock.patch.object(controller.signal, 'signal'))
            stack.enter_context(mock.patch.object(controller.ingress, 'read_file',
                return_value=b'{"profiles":{"service_id":"instance"}}'))
            channel = stack.enter_context(mock.patch.object(controller.control, 'ControllerChannel'))
            stack.enter_context(mock.patch.object(controller, 'Controller', side_effect=initialize))
            verify = stack.enter_context(mock.patch.object(profile_live_reuse, 'validate'))
            controller.main()
            self.assertEqual(verify.call_count, 1)
            controller.main()
            self.assertEqual(verify.call_count, 2)
            self.assertEqual(channel.return_value.close.call_count, 2)

    def test_application_directory_survives_run_controller_and_model_generations(self):
        engine = controller.engine
        base = dict(settings=engine.settings(8080, 0, application_state=dict(
            profile='q4t-objects-v1', directory='', **engine.APPLICATION_LIMITS)),
            model_dir='/model', client_policy={})
        state = ROOT/'.q4t-work/cpu-state-not-created'
        for run_id, controller_id, model_id in [('run1', 1, 1), ('run1', 2, 2),
                                               ('run2', 1, 3)]:
            run = state/'runs'/run_id
            config = service.controller_configuration('/package', 'a'*64, state, run)
            policy_path = run/f'controller-{controller_id}'/f'model-{model_id}'/'client-policy.json'
            args = controller.model_command('/package', base, config, policy_path)
            self.assertEqual(args[args.index('--object-store-dir')+1],
                             str(state/'application-objects'))
            self.assertEqual(args[args.index('--client-policy-file')+1], str(policy_path))
        del config['state_directory']
        with self.assertRaisesRegex(RuntimeError, 'deployment directory'):
            controller.model_command('/package', base, config, policy_path)
        del base['settings']['application_state']
        self.assertNotIn('--object-store-dir',
                         controller.model_command('/package', base, config, policy_path))

    def test_startup_memory_exit_requires_unready_owned_process_and_healthy_device(self):
        for rc, ready, owned, fatal, stopped, expected in [
                (os.EX_TEMPFAIL, False, True, False, False, 'memory'),
                (1, False, True, False, False, 'unknown'),
                (-9, False, True, False, False, 'unknown'),
                (os.EX_TEMPFAIL, True, True, False, False, 'unknown'),
                (os.EX_TEMPFAIL, False, False, False, False, 'unknown'),
                (os.EX_TEMPFAIL, False, True, True, False, 'device'),
                (os.EX_TEMPFAIL, False, True, False, True, 'stop')]:
            with self.subTest(expected=expected, rc=rc, owned=owned, ready=ready):
                actor = controller.Controller.__new__(controller.Controller)
                actor.ready, actor.stopping, actor.quarantined = ready, stopped, False
                actor.monitor = mock.Mock(fatal=fatal)
                actor.model = mock.Mock(pid=345)
                actor.model.poll.return_value = rc
                actor.owner = dict(pid=345 if owned else 346)
                actor.grant = dict(generation=7)
                actor.profiles = mock.Mock()
                actor.progress = None
                if expected == 'memory':
                    actor.progress = mock.Mock()
                    actor.progress.poll.side_effect = OSError('observer closed')
                actor.close_model, actor.record_fault, actor.quarantine = (mock.Mock() for _ in range(3))
                actor.retire_failed_start()
                actor.close_model.assert_called_once_with(startup_memory=expected == 'memory')
                if expected == 'memory':
                    actor.profiles.startup_pressure.assert_called_once_with(7)
                    self.assertEqual(actor.phase, 'WAIT_DEPENDENCY')
                else:
                    actor.profiles.startup_pressure.assert_not_called()
                if expected == 'unknown':
                    actor.record_fault.assert_called_once_with(policy.FaultKind.UNKNOWN_MODEL_EXIT)
                else:
                    actor.record_fault.assert_not_called()
                if expected == 'device':
                    actor.quarantine.assert_called_once_with('device_failure')

    def test_fresh_launch_gate_precedes_grant_when_memory_changes(self):
        actor = object.__new__(controller.Controller)
        actor.package, actor.config = ROOT, dict(manifest_sha256='a'*64)
        actor.settings = dict(memory_unknown_seconds=.3, critical_memory_mib=64)
        actor.profiles = None
        actor.startup_memory_floors = {None: (16 << 30, 10 << 30)}
        actor.startup_bootstrap_bytes = {}
        actor.startup_settle_until = {}
        actor.tick = mock.Mock(return_value=False)
        actor.transaction = mock.Mock()
        candidates = [(None, 'memory_unknown'), (2 << 30, 'memory_headroom'),
                      (8 << 30, 'startup_memory_floor')]
        with mock.patch.object(controller.bundle, 'verify'):
            for available, reason in candidates:
                ok = dict(total_bytes=16 << 30, available_bytes=12 << 30)
                late = dict(total_bytes=16 << 30, available_bytes=available)
                with self.subTest(reason=reason), mock.patch.object(
                        controller.memory, 'read', side_effect=[ok, late]):
                    self.assertTrue(actor.launch_memory_ready())
                    self.assertFalse(actor.load({}))
                    self.assertEqual((actor.phase, actor.reason), ('WAIT_DEPENDENCY', reason))
                    actor.transaction.assert_not_called()

    def test_changed_bundle_quarantines_before_spending_model_budget(self):
        actor = object.__new__(controller.Controller)
        actor.package, actor.config = ROOT, dict(manifest_sha256='a'*64)
        actor.quarantine, actor.transaction = mock.Mock(), mock.Mock()
        for category in (ValueError, RuntimeError, TypeError, KeyError):
            actor.quarantine.reset_mock()
            with mock.patch.object(controller.bundle, 'verify', side_effect=category('changed')):
                self.assertFalse(actor.load({}))
            actor.quarantine.assert_called_once_with('identity_invalid')
            actor.transaction.assert_not_called()

    def test_effective_capacity_mismatch_quarantines_without_retry_or_grant(self):
        from tools.serve_service import capacity, supervisor
        from tools.serve_recovery.test_gateway import config
        actor=object.__new__(controller.Controller)
        actor.settings=controller.engine.settings(8080,0,
            capacity_profile=capacity.normalize(dict(version=1,max_len=4096)))
        actor.settings['operations_port']=0
        actor.base=dict(protocol_sha256='p',files={'q4t':'b'})
        actor.quarantine,actor.transaction=mock.Mock(),mock.Mock()
        observed=dict(process=dict(executable_sha256='b',listener_scope='loopback'),
            protocol='p',configuration=supervisor.expected_configuration())
        raw=controller.ledger.canonical(config(ROOT/'build/cpu-profile')['backend_policy'])
        self.assertIsNone(actor.classify_loaded(observed,raw))
        actor.quarantine.assert_called_once_with('identity_invalid')
        actor.transaction.assert_not_called()

    def test_self_check_uses_eligible_metered_client_or_rejects_configuration(self):
        clients = [dict(id='small', max_prompt_tokens=64, max_output_tokens=8,
                        tokens_per_minute=100),
                   dict(id='check', max_prompt_tokens=512, max_output_tokens=64,
                        tokens_per_minute=576)]
        self.assertEqual(http.self_check_client(dict(clients=clients)), 'check')
        clients[1]['tokens_per_minute'] = 575
        with self.assertRaises(ValueError):
            http.self_check_client(dict(clients=clients))
        clients[1]['tokens_per_minute'] = 0
        self.assertEqual(http.self_check_client(dict(clients=clients)), 'check')

    def test_core_health_separates_context_from_dependency_failure(self):
        self.assertIsNone(controller.health_fault(dict(status='ok', gpu_healthy=True), 200))
        self.assertEqual(controller.health_fault(dict(status='unhealthy', gpu_healthy=False), 503),
                         policy.FaultKind.CUDA_CONTEXT)
        self.assertEqual(controller.health_fault(dict(status='unhealthy', gpu_healthy=True), 503),
                         policy.FaultKind.PLE_UNAVAILABLE)

    def test_invalid_health_is_unknown_not_confirmed_model_failure(self):
        for value, status in (({}, 503), (dict(status='ok', gpu_healthy=1), 200),
                (dict(status='ok', gpu_healthy=False), 200),
                (dict(status='unhealthy', gpu_healthy=False), 200)):
            with self.assertRaises(ValueError):
                controller.health_fault(value, status)

    def test_unconfirmed_exited_compute_is_not_external_live_competition(self):
        records = {10: dict(start_ticks=100, ppid=1, argv=[], executable=''),
                   11: dict(start_ticks=101, ppid=10, argv=[], executable=''),
                   12: dict(start_ticks=102, ppid=1, argv=[], executable='')}
        with mock.patch.object(ownership, 'snapshot', return_value=records):
            observed = ownership.observe(10, 100, [11, 99])
            self.assertEqual(observed, dict(conflicts=[], unconfirmed_compute=[99]))
            self.assertEqual(ownership.observe(10, 100, [12])['conflicts'], [12])
            self.assertEqual(ownership.observe(10, 100, None)['conflicts'], [])

    def test_changed_ancestry_root_is_not_owned(self):
        with self.assertRaises(ValueError):
            ownership.descendants({10: dict(start_ticks=101, ppid=1)}, 10, 100)

    def test_self_check_requires_typed_strict_json_and_complete_response(self):
        good = dict(id='cpu', usage=dict(completion_tokens=5), choices=[dict(
            finish_reason='stop', message=dict(role='assistant', content='{"ok":true}'))])
        for content, finish, tools in (('{"ok":true}', 'stop', []),
            ('{"ok":1}', 'stop', []), ('{"ok":true}', 'length', []),
            ('{"ok":true}', 'stop', [dict(id='forbidden')])):
            good['choices'][0].update(finish_reason=finish,
                message=dict(role='assistant', content=content, tool_calls=tools))
            with mock.patch.object(http, 'request', return_value=dict(http_status=200,
                    body=json.dumps(good))) as request:
                if content == '{"ok":true}' and finish == 'stop' and not tools:
                    self.assertTrue(http.self_check(18080, dict(client='alpha', token='a'*64))['strict_json'])
                else:
                    with self.assertRaises(ValueError):
                        http.self_check(18080, dict(client='alpha', token='a'*64))
                self.assertEqual(request.call_count, 1)

    def test_self_check_explicit_public_data_and_valid_refusal_do_not_retry(self):
        reply=dict(id='cpu-refusal',usage=dict(completion_tokens=12),choices=[dict(
            finish_reason='stop',message=dict(role='assistant',content=None,
                refusal='I cannot provide that response.'))])
        with mock.patch.object(http,'request',return_value=dict(http_status=200,
                body=json.dumps(reply))) as request:
            result=http.self_check(18080,dict(client='alpha',token='a'*64))
            self.assertEqual(result,dict(id='cpu-refusal',usage=dict(completion_tokens=12),
                strict_json=False,native_refusal=True))
            request.assert_called_once()
            body=request.call_args.kwargs['body']
            self.assertIn('{"ok":true}',body['messages'][0]['content'])
            self.assertEqual(body['max_tokens'],64)
            self.assertTrue(body['response_format']['json_schema']['strict'])

    def test_malformed_or_mixed_refusal_is_typed_failure_not_controller_type_error(self):
        good=dict(id='cpu',usage={},choices=[dict(finish_reason='stop',
            message=dict(role='assistant',content=None,refusal='No.'))])
        import copy
        cases=[[],dict(good,choices=[None]),dict(good,choices=[dict(finish_reason='stop')])]
        for update in [dict(content=None,refusal=None),dict(content='{"ok":true}'),
            dict(refusal=''),dict(refusal=12),dict(refusal='  '),
            dict(refusal='<q4t_refusal>no</q4t_refusal>'),
            dict(tool_calls=[dict(id='call')]),dict(function_call=dict(name='f'))]:
            bad=copy.deepcopy(good);bad['choices'][0]['message'].update(update);cases.append(bad)
        bad=copy.deepcopy(good);bad['choices'][0]['finish_reason']='length';cases.append(bad)
        for reply in cases:
            with self.subTest(reply=reply),mock.patch.object(http,'request',return_value=dict(
                    http_status=200,body=json.dumps(reply))) as request:
                with self.assertRaises(ValueError):
                    http.self_check(18080,dict(client='alpha',token='a'*64))
                request.assert_called_once()


class PublicEntryTests(unittest.TestCase):
    def setUp(self):
        base = ROOT/'build/recovery-entry-tests'
        base.mkdir(parents=True, exist_ok=True)
        self.temp = tempfile.TemporaryDirectory(dir=base)
        self.state = Path(self.temp.name)/'state'
        self.package = ROOT/'build/cpu-package-placeholder'

    def tearDown(self):
        self.temp.cleanup()

    def initialize(self):
        with mock.patch.object(service.bundle, 'verify', return_value=dict(
                version=1, repository=str(ROOT))), \
             mock.patch.object(service.subprocess, 'Popen') as spawn:
            result = service.initialize(self.package, 'a'*64, self.state)
            spawn.assert_not_called()
            return result

    def test_initialize_creates_stopped_identity_without_any_process(self):
        result = self.initialize()
        self.assertEqual(result['desired'], 'STOPPED')
        self.assertFalse(result['automatic_start'])
        with mock.patch.object(service.bundle, 'verify', return_value=dict(
                version=1, repository=str(ROOT))):
            with self.assertRaises(FileExistsError):
                service.initialize(self.package, 'a'*64, self.state)

    def test_changed_bundle_cannot_reuse_service_identity(self):
        self.initialize()
        with self.assertRaises(ValueError):
            service.descriptor(self.state, self.package, 'b'*64)

    def test_recovery_marker_is_reported_without_launch_or_private_data(self):
        self.initialize()
        lock = self.state/'test.lock'
        marker = self.state/'test.lock.recovery-required'
        marker.write_text('private configuration')
        manifest = dict(version=1, repository=str(ROOT), lock_path=str(lock))
        before = (self.state/'ledger.json').read_bytes()
        with mock.patch.object(service.bundle, 'verify', return_value=manifest), \
             mock.patch.object(service.subprocess, 'Popen', side_effect=AssertionError('unexpected spawn')):
            for operation in (['run'], ['start', '--daemon']):
                output = io.StringIO()
                with contextlib.redirect_stderr(output):
                    result = service.main(operation + ['--state', str(self.state)],
                                          package=self.package, digest='a'*64)
                self.assertEqual(result, 1)
                self.assertEqual(json.loads(output.getvalue()), dict(
                    status='FAILED', category='RecoveryPending', code='gpu_recovery_required'))
        self.assertEqual(marker.read_text(), 'private configuration')
        self.assertEqual((self.state/'ledger.json').read_bytes(), before)
        self.assertEqual(list((self.state/'runs').iterdir()), [])

    def test_missing_live_guardian_never_uses_old_ready_snapshot(self):
        initialized = self.initialize()
        (self.state/'status.json').write_text('{"state":"READY","business_ready":true}')
        for running in (False, True):
            with self.subTest(running=running):
                if running:
                    with store.Store(self.state, initialized['service_id']) as current:
                        current.transact(dict(id=str(uuid.uuid4()),
                            expected_revision=current.state['revision'],
                            operation='desired', args=dict(state='RUNNING')))
                output = io.StringIO()
                with contextlib.redirect_stdout(output):
                    result = service.main(['status', '--state', str(self.state)],
                                          package=self.package, digest='a'*64)
                self.assertEqual(result, int(running))
                value = json.loads(output.getvalue())
                self.assertEqual(value['state'], 'UNKNOWN' if running else 'STOPPED')
                self.assertFalse(value['business_ready'])
                self.assertFalse(value['live_control'])


if __name__ == '__main__':
    unittest.main()

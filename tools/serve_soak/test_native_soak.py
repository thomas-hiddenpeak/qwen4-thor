"""Targeted native handoff contracts and real CPU child cleanup; no GPU."""
import copy
import hashlib
from http.server import BaseHTTPRequestHandler, HTTPServer
import io
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import threading
from types import SimpleNamespace
import unittest
from unittest import mock

from tools.serve_soak import native_contract as contract
from tools.serve_soak import native_report as report
from tools.serve_soak import native_stage as stage


class ShutdownTests(unittest.TestCase):
    def setUp(self):
        self.plan = dict(service_id='service-a')
        self.initial = dict(self.plan, outer_owner_pid=91, outer_supervised=True,
                            model_generation=1)
        self.stop = dict(self.plan, outer_pid=91, outer_supervised=True,
                         stop_requested=True, business_ready=False,
                         stop_durable=False, cleanup_confirmed=False)
        self.launcher = dict(self.plan, state='STOPPED', stop_requested=True,
                             outer_supervised=True, business_ready=False,
                             stop_durable=True, tree_cleanup_verified=True,
                             cleanup_confirmed=True)
        self.ledger = dict(self.plan, desired='STOPPED', generations=dict(model=1),
                           active=dict(model=None, controller=None, gateway=None))
        self.records = [self.plan, self.initial, self.stop, self.launcher, self.ledger]

    def test_async_control_reply_needs_separate_final_confirmation(self):
        report.verify_shutdown(*self.records)
        self.stop.update(stop_durable=True, cleanup_confirmed=True)
        report.verify_shutdown(*self.records)
        for key in ('stop_durable', 'tree_cleanup_verified', 'cleanup_confirmed'):
            for value in (False, 1):
                with self.subTest(key=key, value=value), \
                        mock.patch.dict(self.launcher, {key: value}), \
                        self.assertRaisesRegex(ValueError, 'durable supervisor'):
                    report.verify_shutdown(*self.records)

    def test_all_records_belong_to_the_requested_supervisor(self):
        for row in self.records:
            with mock.patch.dict(row, service_id='other'), \
                    self.assertRaisesRegex(ValueError, 'service identity'):
                report.verify_shutdown(*self.records)
        for pid in (0, 92, True, '91'):
            with mock.patch.dict(self.stop, outer_pid=pid), \
                    self.assertRaisesRegex(ValueError, 'another supervisor'):
                report.verify_shutdown(*self.records)
        for row in (self.stop, self.launcher):
            for change in (dict(business_ready=True), dict(outer_supervised=False),
                           dict(stop_requested=False)):
                with mock.patch.dict(row, change), self.assertRaisesRegex(ValueError, 'stop was'):
                    report.verify_shutdown(*self.records)

    def test_every_role_must_be_inactive_in_the_original_model_generation(self):
        roles = self.ledger['active']
        for changes in (dict(active={}), dict(active={'model': None}),
                        dict(active=dict(roles, unknown=None)),
                        dict(active=dict(roles, gateway=45)),
                        dict(desired='RUNNING'), dict(generations={}),
                        dict(generations=dict(model=True)), dict(generations=dict(model=2))):
            with self.subTest(changes=changes), mock.patch.dict(self.ledger, changes), \
                    self.assertRaisesRegex(ValueError, 'stopped ledger'):
                report.verify_shutdown(*self.records)


class PreparationTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.out = self.root/'.q4t-work/day'
        self.package = self.root/'package'
        self.receipt = dict(package=str(self.package), manifest_sha256='a'*64)

    def test_project_document_is_checked_before_allocating_service_state(self):
        from tools.serve_service import package
        self.package.mkdir()
        (self.package/'engine').mkdir()
        package.save(self.package/'gateway-policy.json', dict(listen_host='127.0.0.1'))
        package.save(self.package/'engine/client-policy.json', dict(clients=[
            dict(id='alpha', requests_per_minute=30, tokens_per_minute=6000)]))
        service = mock.Mock()
        modules = (SimpleNamespace(NATIVE_SOURCES=set()), None, None, None, service, package)
        def git(argv, **options):
            if 'status' in argv: return b''
            if 'ls-files' in argv: return ''
            self.fail(argv)
        reviewed = lambda *_: (dict(ingress_mode='native', tls=False), self.receipt)
        with mock.patch.object(stage, 'ROOT', self.root), \
             mock.patch.dict(stage.LEGACY, load_modules=lambda: modules), \
             mock.patch.object(stage.subprocess, 'check_output', side_effect=git), \
             mock.patch.object(stage.runpy, 'run_path', return_value=dict(reviewed_package=reviewed)):
            with self.assertRaises(FileNotFoundError) as failure:
                stage.prepare(SimpleNamespace(package=self.package, output=self.out, model='test',
                                              profile='day', audio=False))
        self.assertEqual(Path(failure.exception.filename), self.root/contract.DOCUMENT)
        self.assertFalse(self.out.exists())
        service.initialize.assert_not_called()

    def test_failed_handoff_preserves_state_and_retry_publishes_plan_last(self):
        from tools.serve_recovery import outer_manager
        from tools.serve_service import package
        plan = dict(package=self.receipt, output=str(self.out), day_run_owner='user')
        def initialize(_package, _digest, state):
            state.mkdir()
            return dict(service_id='service')
        service = SimpleNamespace(initialize=initialize)
        self.enterContext(mock.patch.object(outer_manager, 'initialize'))
        configure = self.enterContext(mock.patch.object(outer_manager, 'configure'))
        with self.assertRaisesRegex(OSError, 'handoff store failed'):
            stage.initialize_plan(self.out, plan, service, SimpleNamespace(
                save=mock.Mock(side_effect=OSError('handoff store failed'))))
        failed, = self.out.parent.glob('day.failed-*')
        self.assertTrue((failed/'state').is_dir())
        self.assertFalse((failed/'plan.json').exists())
        self.assertFalse(self.out.exists())
        writes = []
        def write(path, value):
            writes.append(path.name)
            package.save(path, value)
        stage.initialize_plan(self.out, plan, service, SimpleNamespace(save=write))
        self.assertEqual(writes, ['handoff.json', 'plan.json'])
        self.assertEqual(package.read(self.out/'plan.json'), dict(plan, service_id='service'))
        handoff = package.read(self.out/'handoff.json')
        self.assertEqual(handoff['plan'], str(self.out/'plan.json'))
        for operation in ('status', 'stop'):
            self.assertEqual(handoff[operation], [str(self.package/'bin/q4t'), 'service',
                             operation, '--state', str(self.out/'state')])
        self.assertTrue(handoff['user_runs_day'])
        self.assertFalse(handoff['automatically_started'])
        self.assertFalse(handoff['persistent_service_installed'])
        configure.assert_called_with(self.out/'state', self.package, 'a'*64, enabled=True)


class ContractTests(unittest.TestCase):
    def plan(self, profile='short'):
        return dict(version=1, scenario='native_soak_'+profile,
            requests=contract.requests('fixture'),
            **contract.configuration(profile), automatic_request_replay=False,
            day_run_owner='user')

    def test_profile_preserves_duration_owner_and_exact_model_work(self):
        short, day = contract.configuration('short'), contract.configuration('day')
        self.assertEqual(short['limits']['chats'], 16)
        self.assertEqual(day['seconds'], 24*3600)
        self.assertEqual(day['limits']['chats'], day['cycles']*5+1)
        for value in (short, day):
            self.assertEqual(value['limits']['starts'], 1)
            self.assertEqual(value['limits']['probes'], 0)
            self.assertEqual(value['cycles']*value['interval'], value['seconds'])
        self.assertEqual(contract.validate_plan(self.plan()), short)

    def test_plan_cannot_silently_raise_limits_or_replay(self):
        for mutation in ('limits', 'owner', 'replay', 'duration'):
            plan = self.plan()
            if mutation == 'limits': plan['limits']['starts'] += 1
            elif mutation == 'owner': plan['day_run_owner'] = 'automatic'
            elif mutation == 'replay': plan['automatic_request_replay'] = True
            else: plan['seconds'] = 1
            with self.subTest(mutation=mutation), self.assertRaises(ValueError):
                contract.validate_plan(plan)

    def test_check_rejects_changed_workload_before_any_package_access(self):
        for label, change in (
            ('json', {'temperature': False}), ('json', {'model': 'other'}),
            ('sse', {'stream': False}), ('sse', {'stream_options': {}}),
            ('schema', {'response_format': {'type': 'json_object'}}),
            ('tool', {'tool_choice': 'auto'}), ('tool', {'max_completion_tokens': 129}),
            ('tool', {'parallel_tool_calls': 0}), ('tool', {'tools': []}),
            ('json', {'extra': 1}),
        ):
            plan = self.plan('day')
            plan['requests'][label].update(change)
            with self.subTest(change=change), self.assertRaisesRegex(
                    ValueError, 'Chat workload changed'):
                stage.check(plan)
        plan = self.plan()
        del plan['requests']
        with self.assertRaisesRegex(ValueError, 'missing native Chat workload'):
            stage.check(plan)

    def test_only_fresh_driver_credentials_can_vary_between_rounds(self):
        expected = contract.requests('fixture')['json']
        seen, tokens = set(), set()
        valid = dict(expected, request_id='native-soak-'+'1'*32, cancel_token='2'*64)
        contract.validate_request('json', valid, expected, seen, tokens)
        fresh = dict(valid, request_id='native-soak-'+'3'*32, cancel_token='4'*64)
        for change in (dict(cancel_token=valid['cancel_token']),
                       dict(request_id=valid['request_id']), dict(cancel_token=''),
                       dict(request_id='x'), dict(enable_thinking=0),
                       dict(messages=[]), dict(stream=True), dict(seed=0)):
            with self.subTest(change=change), self.assertRaises(ValueError):
                contract.validate_request('json', dict(fresh, **change), expected, seen, tokens)
        contract.validate_request('json', fresh, expected, seen, tokens)
        self.assertEqual(len(seen), 2)
        self.assertEqual(len(tokens), 2)

    def test_ambiguous_schema_answer_and_tool_arguments_are_rejected(self):
        for text in ('{"answer":0,"answer":42}', '{"answer":42.00000000000000001}'):
            with self.subTest(text=text), self.assertRaises(ValueError):
                contract.validate_completion('schema', dict(
                    message=dict(content=text), finish_reason='stop'))
        message = self.message()
        message['tool_calls'][0]['function']['arguments'] = (
            '{"path":"other","path":' + json.dumps(contract.DOCUMENT) + '}')
        with self.assertRaises(ValueError):
            contract.answer_request(contract.requests('fixture')['tool'], message, b'data')

    def test_answer_must_preserve_the_original_prompt_and_full_call(self):
        original = contract.requests('fixture')['tool']
        expected, reply = contract.continuation(original, self.message(), 'a'*64)
        self.assertEqual(reply['tool_call_id'], 'call-a')
        for change in ('prefix', 'tool_call_id', 'content', 'extra', 'choice'):
            body = copy.deepcopy(expected)
            if change == 'prefix':
                body['messages'][0]['content'] = 'Changed task'
            elif change == 'extra':
                body['messages'].insert(0, original['messages'][0])
            elif change == 'choice':
                body['tool_choice'] = 'auto'
            else:
                body['messages'][-1][change] = 'different'
            body.update(request_id='native-soak-'+'1'*32, cancel_token='2'*64)
            with self.subTest(change=change), self.assertRaises(ValueError):
                contract.validate_request('answer', body, expected, set(), set())

    def test_day_timeline_binds_first_hour_last_reservations_and_lease(self):
        config = contract.configuration('day', audio=True)
        idle = [20 + i*60 for i in range(1440)]
        ready = [9] + [t + 0.1 for t in idle]
        events = []
        for cycle in range(1435, 1441):
            labels = ('json', 'sse', 'schema', 'tool', 'answer')
            if cycle == 1440:
                labels += ('speech', 'asr')
            for offset, label in enumerate(labels):
                events.append(dict(kind='chats', ordinal=7220+len(events),
                    label=f'cycle-{cycle:04d}-{label}',
                    monotonic_ns=(10 + (cycle-1)*60 + offset)*10**9))
        budget = dict(event_tail_only=True, events=events, counts=dict(controls=85000))
        args = dict(lease_start=1, guard_seconds=86480, run_seconds=86500,
                    result=dict(seconds=86450, budget=budget), ready=ready, idle=idle,
                    progress=86400, soak=86401, hour=3600)
        contract.verify_timeline(config, **args)
        # Business can overrun a slot. A checkpoint can only follow its
        # resource sample and must precede the next drain.
        late = idle.copy()
        late[59] += 55
        delayed = dict(idle=late, ready=[9] + [t+0.1 for t in late])
        contract.verify_timeline(config, **args | delayed | dict(hour=3606))
        for change in (delayed, dict(hour=3650), dict(guard_seconds=86399),
                       dict(soak=86500), dict(progress=86402),
                       dict(ready=ready[:-1]), dict(idle=[20, 21] + idle[2:]),
                       dict(ready=ready[:10]+ready[11:])):
            with self.subTest(field=list(change)), self.assertRaises(ValueError):
                contract.verify_timeline(config, **args | change)
        for change in (dict(ordinal=7250), dict(label='cycle-1440-speech'),
                       dict(monotonic_ns=1), dict(monotonic_ns=86410*10**9)):
            with self.subTest(change=change), self.assertRaises(ValueError), \
                    mock.patch.dict(events[-1], change):
                contract.verify_timeline(config, **args)
        events.pop(0)
        with self.assertRaisesRegex(ValueError, 'reservation history'):
            contract.verify_timeline(config, **args)

    def test_checkpoint_requires_real_time_and_all_cycles(self):
        for profile, cycles, elapsed, final in (
            ('short', 3, 59, True), ('short', 2, 60, True),
            ('short', 180, 3600, False), ('day', 60, 3599, False),
            ('day', 59, 3600, False), ('day', 1440, 86399, True)):
            with self.subTest(profile=profile, cycles=cycles, elapsed=elapsed), \
                    self.assertRaises(ValueError):
                contract.checkpoint(profile, cycles, elapsed, final=final)
        self.assertFalse(contract.checkpoint('day', 60, 3600)[
            'day_scale_stability_proved'])
        self.assertTrue(contract.checkpoint('day', 1440, 86400, final=True)[
            'day_scale_stability_proved'])

    def test_resource_growth_checks_only_original_process_quantities(self):
        rows = [dict(rss=1000, anon=100, fds=5, threads=3) for _ in range(20)]
        accepted = contract.resource_envelope(rows)
        self.assertFalse(accepted['physical_ram_peak_proved'])
        for key in contract.GROWTH:
            changed = copy.deepcopy(rows)
            changed[-1][key] += contract.GROWTH[key]+1
            with self.subTest(key=key), self.assertRaises(ValueError):
                contract.resource_envelope(changed)
        with self.assertRaises(ValueError):
            contract.resource_envelope(rows[:16])

    def test_workload_keeps_json_sse_schema_and_actual_tool(self):
        values = contract.requests('served-model')
        self.assertEqual(set(values), {'json', 'sse', 'schema', 'tool'})
        self.assertTrue(values['sse']['stream'])
        self.assertEqual(values['schema']['response_format']['json_schema'][
            'schema']['properties']['answer']['const'], 42)
        self.assertEqual(values['tool']['tool_choice'], 'required')
        self.assertTrue(all(v['model'] == 'served-model' for v in values.values()))

    def message(self):
        return dict(role='assistant', content=None, tool_calls=[dict(id='call-a',
            type='function', function=dict(name='project_document',
                arguments=json.dumps(dict(path=contract.DOCUMENT))))])

    def test_tool_continuation_binds_actual_bytes_and_original_call(self):
        request = contract.requests('model')['tool']
        original = copy.deepcopy(request)
        message = self.message()
        data = b'actual CPU project fixture'
        follow, reply, digest = contract.answer_request(request, message, data)
        self.assertEqual(digest, hashlib.sha256(data).hexdigest())
        self.assertEqual(reply['tool_call_id'], 'call-a')
        self.assertEqual(follow['messages'][-2:], [message, reply])
        self.assertEqual(request, original)
        self.assertEqual(follow['tool_choice'], 'none')
        self.assertTrue(follow['stream'])

    def test_unexpected_or_duplicate_tool_is_never_executed(self):
        for kind in ('other-name', 'other-path', 'duplicate', 'malformed'):
            message = self.message()
            function = message['tool_calls'][0]['function']
            if kind == 'other-name': function['name'] = 'another_tool'
            elif kind == 'other-path': function['arguments'] = '{"path":"/etc/passwd"}'
            elif kind == 'duplicate': message['tool_calls'] *= 2
            else: function['arguments'] = '{'
            with self.subTest(kind=kind), self.assertRaises(ValueError):
                contract.answer_request({}, message, b'not executed')

    def test_completion_rejects_truncation_wrong_quality_and_extra_tool(self):
        valid = dict(message=dict(content='42'), finish_reason='stop')
        contract.validate_completion('json', valid)
        for changed in (dict(valid, finish_reason='length'),
                        dict(valid, message=dict(content='43')),
                        dict(valid, message=dict(content='42', tool_calls=[{}]))):
            with self.assertRaises(ValueError):
                contract.validate_completion('json', changed)
        with self.assertRaises(ValueError):
            contract.validate_completion('schema', valid)


class RecordedChatTests(unittest.TestCase):
    def read(self, label, usage, choices=None):
        body = dict(contract.requests('fixture')[label], request_id='test')
        common = dict(id='test', model='fixture')
        if body['stream']:
            def frame(rows, **fields):
                event = dict(common, object='chat.completion.chunk', choices=rows, **fields)
                return b'data: ' + json.dumps(event).encode() + b'\n\n'

            raw = (frame([dict(index=0, delta=dict(role='assistant', content=''),
                               finish_reason=None)]) +
                   frame([dict(index=0, delta=dict(content='42'), finish_reason=None)]) +
                   frame([dict(index=0, delta={}, finish_reason='stop')]) +
                   frame([], usage=usage) + b'data: [DONE]\n\n')
        else:
            if choices is None:
                choices = [dict(index=0, message=dict(role='assistant', content='42'),
                                finish_reason='stop')]
            raw = json.dumps(dict(common, object='chat.completion', choices=choices,
                                  usage=usage)).encode()
        return report.read_chat_wire(io.BytesIO(raw), body)

    def test_request_controls_match_usage_even_when_totals_balance(self):
        base = dict(prompt_tokens=3, completion_tokens=2, total_tokens=5)
        prediction = dict(base, completion_tokens_details=dict(
            accepted_prediction_tokens=1, rejected_prediction_tokens=0))
        thinking = dict(base, completion_tokens_details=dict(reasoning_tokens=1),
                        q4t_thinking_budget=dict(limit=1, consumed=1, forced_closure_tokens=0))
        for label in ('json', 'sse'):
            with self.subTest(label=label):
                self.assertEqual(self.read(label, base)['message']['content'], '42')
                with self.assertRaisesRegex(ValueError, 'prediction usage differs'):
                    self.read(label, prediction)
                with self.assertRaisesRegex(ValueError, 'thinking budget differs'):
                    self.read(label, thinking)

    def test_extra_choices_and_undeclared_tools_never_become_results(self):
        usage = dict(prompt_tokens=3, completion_tokens=2, total_tokens=5)
        answer = dict(message=dict(role='assistant', content='42'), finish_reason='stop')
        with self.assertRaisesRegex(ValueError, 'choice count mismatch'):
            self.read('json', usage, [dict(answer, index=k) for k in range(2)])
        call = dict(id='call', type='function', function=dict(name='wrong', arguments='{}'))
        choice = dict(index=0, finish_reason='tool_calls',
                      message=dict(role='assistant', content=None, tool_calls=[call]))
        with self.assertRaisesRegex(ValueError, 'tool|function'):
            self.read('tool', usage, [choice])


class PrivateTests(unittest.TestCase):
    def setUp(self):
        root = stage.ROOT/'.q4t-work'
        root.mkdir(mode=0o700, exist_ok=True)
        temporary = tempfile.TemporaryDirectory(dir=root)
        self.addCleanup(temporary.cleanup)
        self.path = Path(temporary.name)

    def test_native_stage_selects_the_collectors_rotation_size(self):
        from tools.serve_soak import evidence
        with mock.patch.object(evidence, 'require_disk_reserve'), \
             mock.patch.object(evidence, 'Capture'), \
             mock.patch.object(stage.subprocess, 'Popen', side_effect=OSError('test guard launch')) as spawn:
            with self.assertRaisesRegex(ValueError, 'native soak execution or evidence incomplete'):
                stage.guarded_run(dict(output=str(self.path), profile='short'), self.path/'plan.json')
        argv = spawn.call_args.args[0]
        options = argv[:argv.index('--')]
        self.assertIn('--inherit-lease', options)
        self.assertEqual(options[options.index('--compute-backend')+1], 'nvml')
        self.assertEqual(options[options.index('--log-max-bytes')+1],
                         str(evidence.ROTATION_BYTES))

    def test_retention_report_requires_both_complete_archive_chains(self):
        from tools.serve_soak import evidence
        size = evidence.ROTATION_BYTES
        lease = dict(retention=dict(bytes_per_file=size, generations=2,
                                    complete_history_retained=False))
        record = dict(bytes=2*size+1, rotations=2, complete_observed_chain=True)
        logs = {name: dict(record) for name in ('events.jsonl', 'nvml-queries.jsonl')}
        report.verify_retention(lease, logs)
        for bad_lease, bad_logs in [
            ({}, logs), (lease, {'events.jsonl': record}),
            (lease, dict(logs, **{'events.jsonl':dict(record, rotations=1)})),
            (lease, dict(logs, **{'nvml-queries.jsonl':dict(record, complete_observed_chain=False)})),
        ]:
            with self.subTest(lease=bad_lease, logs=bad_logs), self.assertRaises(ValueError):
                report.verify_retention(bad_lease, bad_logs)

    def test_space_check_rejects_short_and_day_below_the_exact_reserve(self):
        from tools.serve_soak import evidence
        path = self.path/'plan.json'
        for profile in ('short', 'day'):
            plan = dict(output=str(self.path), profile=profile, package={})
            path.write_text(json.dumps(plan))
            for free, accepted in ((12*1024**3-1, False), (12*1024**3, True)):
                with self.subTest(profile=profile, free=free), \
                     mock.patch.object(stage, 'check', return_value={}), \
                     mock.patch.object(stage.sys, 'argv', ['stage', 'check', '--plan', str(path)]), \
                     mock.patch.object(evidence.shutil, 'disk_usage', return_value=SimpleNamespace(free=free)) as usage, \
                     mock.patch('builtins.print') as output:
                    if accepted:
                        self.assertEqual(stage.main(), 0)
                        self.assertEqual(json.loads(output.call_args.args[0])['model_actions'], 0)
                    else:
                        with self.assertRaisesRegex(evidence.EvidenceAbort, '12GiB'):
                            stage.main()
                        output.assert_not_called()
                    usage.assert_called_once_with(self.path)

    def test_run_with_insufficient_space_preserves_an_unused_plan(self):
        from tools.serve_soak import evidence
        path = self.path/'plan.json'
        plan = dict(output=str(self.path))
        path.write_text(json.dumps(plan))
        with mock.patch.object(evidence.shutil, 'disk_usage', return_value=SimpleNamespace(free=0)), \
             mock.patch.object(evidence, 'Capture', side_effect=AssertionError('capture started')) as capture, \
             mock.patch.object(stage.subprocess, 'Popen', side_effect=AssertionError('guard started')) as guard:
            with self.assertRaisesRegex(evidence.EvidenceAbort, '12GiB'):
                stage.guarded_run(plan, path)
            guard.assert_not_called()
            capture.assert_not_called()
        self.assertEqual(list(self.path.iterdir()), [path])
        self.assertEqual(json.loads(path.read_text()), plan)

    def test_metrics_use_operations_listener_and_reject_unusable_snapshot(self):
        from tools.serve_ops import fixtures
        from tools.serve_ops import contracts as ops_contracts
        values = fixtures.metrics(version=5)
        values.update({name: 0 for name in ops_contracts.METRICS_V5_ADDITIONS})
        values.update(q4t_requests_total=6, q4t_requests_success_total=6,
                      q4t_seq_slots_free=1, q4t_seq_slots_total=1)
        state = dict(status=200, body=fixtures.text_metrics(values), public=0)

        class Handler(BaseHTTPRequestHandler):
            def do_GET(handler):
                public = handler.server is front
                if public:
                    state['public'] += 1
                body = state['body'].encode()
                handler.send_response(404 if public else state['status'])
                handler.send_header('Content-Type', 'text/plain')
                handler.send_header('Content-Length', str(len(body)))
                handler.end_headers()
                handler.wfile.write(body)

            def log_message(*_args):
                pass

        front = HTTPServer(('127.0.0.1', 0), Handler)
        operations = HTTPServer(('127.0.0.1', 0), Handler)
        threads = [threading.Thread(target=s.serve_forever, daemon=True)
                   for s in (front, operations)]
        for thread in threads:
            thread.start()
        try:
            actor = stage.Stage.__new__(stage.Stage)
            actor.port = front.server_port
            actor.policy = dict(upstream_operations_port=operations.server_port)
            actor.engine = SimpleNamespace(require=contract.require)
            actor.budget = mock.Mock()
            actor.output = self.path
            result = actor.metrics('cpu', 6)
            self.assertEqual(result['q4t_requests_total'], 6)
            observed = report.read(self.path/'cpu-metrics.json')['observations']
            self.assertEqual(observed[-1]['response']['body'], state['body'])
            for status, body in ((404, state['body']), (200, 'incomplete 1\n')):
                state.update(status=status, body=body)
                with self.assertRaises(ValueError):
                    actor.metrics('invalid', 6)
                saved = report.read(self.path/'invalid-metrics.json')[
                    'observations'][-1]
                self.assertEqual(saved['response']['body'], body)
                self.assertNotIn('values', saved)
            self.assertEqual(state['public'], 0)
        finally:
            for server in (front, operations):
                server.shutdown()
                server.server_close()
            for thread in threads:
                thread.join(timeout=2)

    def test_budget_charges_before_work_and_refuses_another_start(self):
        budget = stage.Budget(self.path, initialize=True,
                             limits=contract.configuration('short')['limits'])
        self.assertEqual(budget.reserve('starts', 'first'), 1)
        with self.assertRaises(ValueError): budget.reserve('starts', 'replay')
        with self.assertRaises(ValueError): budget.reserve('probes', 'unexpected')
        self.assertEqual(report.read(self.path/'counts.json')['counts']['starts'], 1)

    def test_budget_event_tail_is_bounded_without_resetting_counts(self):
        budget = stage.Budget(self.path, initialize=True,
                             limits=contract.configuration('day')['limits'])
        for number in range(80): budget.reserve('chats', str(number))
        value = report.read(self.path/'counts.json')
        self.assertEqual(value['counts']['chats'], 80)
        self.assertEqual(len(value['events']), 32)
        self.assertEqual(value['events'][0]['ordinal'], 49)
        self.assertTrue(value['event_tail_only'])

    def fixture(self):
        for name in ('execution', 'capture', 'lease'): (self.path/name).mkdir()
        for name in ('plan.json', 'run.json', 'lease/exit.json'):
            (self.path/name).write_text('{}')
        (self.path/'execution/response-wire.bin').write_bytes(b'CPU wire')

    def test_original_wire_seal_detects_mutation(self):
        self.fixture()
        sealed = report.seal(self.path)
        self.assertEqual(report.verify_seal(self.path), sealed)
        (self.path/'execution/response-wire.bin').write_bytes(b'changed wire')
        with self.assertRaises(ValueError): report.verify_seal(self.path)

    def test_supplemental_audit_requires_pinned_plan_and_complete_evidence(self):
        self.fixture()
        plan = dict(version=1, scenario='native_soak_short',
            **contract.configuration('short'), requests=contract.requests('model'),
            automatic_request_replay=False, day_run_owner='user', output=str(self.path))
        (self.path/'plan.json').write_text(json.dumps(plan))
        digest = report.seal(self.path)['files']['plan.json']
        for audit in (report.audit_chat, report.audit_business):
            with self.assertRaisesRegex(ValueError, 'unexpected native soak plan digest'):
                audit(self.path, '0'*64)
            with self.assertRaisesRegex(ValueError, 'records missing'):
                audit(self.path, digest)

    def test_duplicate_plan_or_record_field_cannot_hide_another_value(self):
        path = self.path/'request.json'
        path.write_text('{"stream":false,"stream":true}')
        with self.assertRaisesRegex(ValueError, 'duplicate JSON key'):
            report.read(path)

    def test_evidence_boundary_rejects_links_and_parent_traversal(self):
        self.fixture()
        wire = self.path/'execution/response-wire.bin'
        wire.unlink()
        wire.symlink_to(self.path/'plan.json')
        with self.assertRaises(ValueError): report.seal(self.path)
        (self.path/'seal.json').write_text(json.dumps(dict(version=1,
            files={'../outside': '0'*64})))
        with self.assertRaises(ValueError): report.verify_seal(self.path)
        with self.assertRaisesRegex(ValueError, 'records missing'):
            report.require_records(contract.configuration('short'),
                                   dict(files={'plan.json': '0'*64}))

    def test_fresh_native_entry_does_not_preload_checkout_production(self):
        code = ('import runpy,sys; runpy.run_path(sys.argv[1]); '
                'assert not any(n.startswith(("tools.serve_recovery",'
                '"tools.serve_service")) for n in sys.modules)')
        result = subprocess.run([sys.executable, '-I', '-B', '-c', code,
            str(stage.ROOT/'tools/serve_soak/native_stage.py')],
            capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_guard_error_reaps_only_its_actual_cpu_child(self):
        from tools.serve_soak import evidence
        original = subprocess.Popen
        children = []

        def cpu_child(_argv, **options):
            child = original([sys.executable, '-I', '-B', '-c',
                              'import time; time.sleep(20)'], **options)
            children.append(child)
            return child

        capture = mock.Mock()
        capture.check.side_effect = RuntimeError('CPU evidence failure')
        before = signal.getsignal(signal.SIGTERM)
        with mock.patch.object(stage, 'check'), \
             mock.patch.object(evidence, 'require_disk_reserve'), \
             mock.patch.object(evidence, 'Capture', return_value=capture), \
             mock.patch.object(stage.subprocess, 'Popen', side_effect=cpu_child), \
             self.assertRaisesRegex(ValueError, 'execution or evidence'):
            stage.run_guard(dict(output=str(self.path), profile='short',
                wall_seconds=5), self.path/'unused-plan.json')
        self.assertEqual(len(children), 1)
        self.assertEqual(children[0].returncode, -signal.SIGTERM)
        self.assertFalse(Path('/proc', str(children[0].pid)).exists())
        self.assertEqual(signal.getsignal(signal.SIGTERM), before)
        self.assertEqual(report.read(self.path/'run.json')['status'], 'FAILED')
        capture.close.assert_called_once()


if __name__ == '__main__':
    unittest.main()

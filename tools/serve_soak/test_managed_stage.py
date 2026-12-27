"""CPU cases for managed enrollment, private execution and native cleanup."""
import json
import os
from pathlib import Path
import socket
import struct
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tools.serve_soak import managed_guard as guard, managed_plan as plan
from tools.serve_soak import managed_report, managed_stage as stage
from tools.serve_soak import native_contract as contract, native_report


class ManagedTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.out = Path(temp.name)

    def test_bound_plan_cannot_opt_out_of_audio_or_change_registration(self):
        path = self.out/'plan.json'
        data = dict(version=3, managed=dict(format=plan.FORMAT, cycle='A'),
            scenario='native_soak_audio_day', service_id='private', source_commit='a'*40,
            **contract.configuration('day', audio=True), audio_roundtrip=dict(styles=[{}, {}]),
            requests=contract.requests('m'), automatic_request_replay=False, day_run_owner='user')
        path.write_text(json.dumps(data))
        with mock.patch.object(plan, 'make', return_value=data):
            self.assertEqual(plan.check(path, plan.sha(path)), data)
            for change in (dict(audio_cycles=[1]), dict(day_run_owner='agent'),
                           dict(managed=dict(format=plan.FORMAT, cycle='B')),
                           dict(limits=dict(data['limits'], starts=2))):
                path.write_text(json.dumps(dict(data, **change)))
                with self.assertRaises(ValueError):
                    plan.check(path, plan.sha(path))
            with self.assertRaises(ValueError):
                plan.check(path, 'c'*64)
        self.assertEqual(contract.business_count(data, 60), 304)
        self.assertEqual(contract.business_count(data, 1440), 7250)

    def test_budget_denies_probe_and_additional_exec_before_grant(self):
        paths = guard.images(self.out)
        for path in paths:
            path.parent.mkdir()
            path.touch()
        (self.out/'execution').mkdir()
        local, kernel = socket.socketpair()
        self.addCleanup(local.close)
        self.addCleanup(kernel.close)
        with mock.patch.dict(os.environ, Q4T_VALIDATION_EXEC_FD=str(local.fileno())):
            gate = guard.ExecutionGate(self.out, self.out)
        for image, allowed in ((1, False), (0, True), (0, False)):
            fd = os.open(paths[image], os.O_RDONLY)
            kernel.sendall(gate.header.pack(24, 3, 0, 24, 0x40000, fd, os.getpid()))
            if allowed:
                gate.poll(0)
            else:
                with self.assertRaises(ValueError):
                    gate.poll(0)
            self.assertEqual(struct.unpack('=iI', kernel.recv(8)), (fd, 1 if allowed else 2))
        self.assertEqual(gate.allowed, 1)

    def test_helper_must_be_a_direct_child_of_the_original_model(self):
        initial = dict(controller_pid=7, controller_start_ticks=11,
                       model_pid=8, model_start_ticks=12)
        model = dict(pid=8, ticks=12, parent=7, parent_ticks=11, model=True,
                     worker=False, probe=False, permitted=True, monotonic=1.5)
        worker = dict(model, pid=9, ticks=15, parent=8, parent_ticks=12, model=False,
                      worker=True, monotonic=2.)
        check = managed_report.verify_executions
        self.assertEqual(check(iter([model, worker]), initial, 1), model)
        for row in (model, dict(worker, parent=7), dict(worker, parent_ticks=13),
                    dict(worker, probe=True), dict(worker, permitted=False)):
            with self.assertRaises(ValueError):
                check(iter([model, row]), initial, 1)

    def test_admission_retains_every_sample_and_resets_the_streak(self):
        actor = stage.managed_actor
        profile = dict(startup_memory=dict(required_bytes=1024))
        values = [524289, 524288, 524289, 524289, 524289, 524289]
        with mock.patch.object(plan, 'read', return_value=profile), mock.patch.object(
                Path, 'read_text', side_effect=[f'MemAvailable: {v} kB' for v in values]), \
                mock.patch.object(actor.time, 'sleep'):
            actor.admit(self.out, self.out)
        rows = [json.loads(x) for x in (self.out/'admission.jsonl').read_text().splitlines()]
        self.assertEqual([row['available'] for row in rows], [n * 1024 for n in values])
        self.assertTrue(all(r['threshold'] == 524289 * 1024 for r in rows))

    def test_host_namespaces_cannot_pass_as_isolated(self):
        parent = {'Q4T_SOAK_HOST_'+n.upper(): str(os.stat('/proc/self/ns/'+n).st_ino)
                  for n in ('mnt', 'net')}
        with mock.patch.dict(os.environ, parent), mock.patch.object(
                socket, 'if_nameindex', return_value=[(1, 'lo')]), self.assertRaises(ValueError):
            stage.require_isolated({})

    def test_stale_stop_or_unsafe_recovery_is_refused(self):
        clean = dict(desired='STOPPED', state='STOPPED', owner='none', stop_durable=True,
                     cleanup_confirmed=True, live_control=False, protected=False,
                     quarantined=False, business_ready=False, reconciliation_required=False)
        plan.stopped(clean)
        for name, value in clean.items():
            with self.subTest(field=name), self.assertRaises(ValueError):
                plan.stopped(dict(clean, **{name: not value}))

    def test_managed_evidence_cannot_use_old_launcher_or_skip_an_exec_record(self):
        p = dict(managed={}, cycles=0, profile='short')
        common = {'plan.json', 'run.json', 'lease/exit.json', 'capture/capture.json',
            'capture/events.jsonl', 'capture/nvml-queries.jsonl'}
        common.update('execution/'+k for k in ('status.jsonl', 'result.json',
            'counts.json', 'stopped-ledger.json', 'initial-ready.json', 'soak.json',
            'progress.json', 'launcher-result.json', 'outer-stop.json', 'self-check-1.json'))
        complete = common | {'execution/'+n for n in managed_report.RECORDS}
        native_report.require_records(p, dict(files=dict.fromkeys(complete)))
        for name in managed_report.RECORDS:
            with self.subTest(name=name), self.assertRaises(ValueError):
                native_report.require_records(p, dict(files=dict.fromkeys(complete-{'execution/'+name})))

    def test_day_never_runs_from_check_short_or_a_repeat(self):
        with mock.patch.object(stage.binding, 'check', return_value={'profile': 'day', 'package': {'package': 'p'}}), \
                mock.patch.object(stage, 'unused'), mock.patch.object(guard, 'enter') as enter, \
                mock.patch.object(sys, 'argv', ['driver', 'run-short', '--plan', 'p', '--sha256', 'a']):
            with self.assertRaises(ValueError):
                stage.main()
            enter.assert_not_called()
        (self.out/'state').mkdir()
        with self.assertRaisesRegex(ValueError, 'previous'):
            stage.unused(self.out)


if __name__ == '__main__':
    unittest.main()

"""Unprivileged regressions for native recovery admission and observation."""
from contextlib import ExitStack, nullcontext, redirect_stdout
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest import mock

from tools.serve_recovery import cold_host, deployment, host_entry as entry, host_handoff


class ProbeTests(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        build = Path('build').absolute()
        build.mkdir(exist_ok=True)
        self.state = Path(stack.enter_context(tempfile.TemporaryDirectory(dir=build)))
        value = dict(state=str(self.state), phase='ready', enabled=True,
                     artifact=dict(package='cpu', manifest_sha256='a'*64))
        self.checked = dict(outer_enabled=True, outer_revision=4)
        self.policy = dict(enabled=True, revision=4, pending=None, protected=False)
        self.core = dict(desired='RUNNING', active=False, quarantined=False)
        stack.enter_context(mock.patch.object(entry.host, 'public', return_value=value))
        stack.enter_context(mock.patch.object(entry.lifecycle, 'selected_state', return_value={}))
        self.read = stack.enter_context(mock.patch.object(
            entry.lifecycle, 'read_family', return_value=self.policy))
        self.ledger = stack.enter_context(mock.patch.object(
            entry.native, 'read_ledger', return_value=self.core))

    def probe(self):
        return entry.probe(self.state, self.checked)

    def test_only_runtime_lock_conflict_reports_an_owner(self):
        with deployment.claim(self.state, name='outer-runtime.lock'):
            result = self.probe()
        self.assertTrue(result['entry_owned'])
        self.assertFalse(result['resume_needed'])
        self.read.assert_not_called()
        self.read.side_effect = BlockingIOError
        with self.assertRaises(BlockingIOError):
            self.probe()
        self.read.side_effect = None
        self.ledger.side_effect = BlockingIOError
        with self.assertRaises(BlockingIOError):
            self.probe()
        self.ledger.side_effect = None
        self.assertEqual(self.probe()['reason'], 'entry_absent')

    def test_revoked_and_rearmed_policies_retire_old_probe(self):
        for enabled, reason in ((False, 'outer_disabled'), (True, 'outer_changed')):
            self.policy.update(enabled=enabled, revision=self.policy['revision'] + 1)
            result = self.probe()
            self.assertEqual(result['reason'], reason)
            self.assertEqual(result['outer_enabled'], enabled)
            self.assertFalse(result['resume_needed'] or result['entry_owned'])
        self.ledger.assert_not_called()

    def test_preserve_pending_reconciliation_without_activation(self):
        self.core.update(desired='STOPPED', active=True, quarantined=True)
        self.policy.update(pending={'serial': 1}, protected=True)
        result = self.probe()
        self.assertEqual(result['reason'], 'original_tree_reconciliation')
        self.assertTrue(result['resume_needed'])
        self.assertFalse(result['model_actions'])

    def test_protected_core_or_outer_has_no_admission(self):
        for outer in (False, True):
            self.policy.update(protected=outer)
            self.core.update(quarantined=not outer)
            result = self.probe()
            self.assertEqual(result['reason'], 'protected')
            self.assertFalse(result['resume_needed'])


class EnsureTests(unittest.TestCase):
    def test_pending_ensure_rechecks_intent_and_grant_after_bootstrap(self):
        first = dict(resume_needed=True, entry_owned=False, outer_revision=4)
        value = dict(phase='ready', enabled=True, artifact={}, installation_id='cpu',
                     state='state', resource={}, service_id='service', revision=7,
                     runtime_uid=123, runtime_gid=123)
        with ExitStack() as stack:
            def patch(obj, name, result=None):
                return stack.enter_context(mock.patch.object(obj, name, return_value=result))

            patch(entry.os, 'geteuid', 0)
            patch(entry.host, 'exclusive').side_effect = nullcontext
            patch(entry.host, 'load', value)
            patch(entry.host, 'public', value)
            patch(entry.host, 'check_resource')
            patch(entry.artifact, 'verify', entry.ROOT)
            patch(host_handoff, 'admission')
            patch(host_handoff, 'require_admission')
            patch(cold_host, 'selected', False)
            patch(cold_host, 'ensure', dict(selected=False))
            check = patch(entry.host, 'check_runtime')
            launch = patch(entry.resource_launch, 'enter')
            for reason in ('operator_stopped', 'entry_already_owned', 'outer_disabled',
                           'protected', 'outer_changed'):
                current = dict(first, resume_needed=reason == 'outer_changed',
                               entry_owned=reason == 'entry_already_owned',
                               reason=reason, model_actions=False, outer_revision=6)
                check.side_effect = [first, current]
                with redirect_stdout(io.StringIO()) as output:
                    self.assertEqual(entry.privileged('host', 'ensure'), 0)
                reply = json.loads(output.getvalue())
                self.assertEqual((reply['status'], reply['reason']), ('NO_ACTION', reason))
                self.assertFalse(reply['model_actions'])
                launch.assert_not_called()

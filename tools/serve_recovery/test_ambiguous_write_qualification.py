"""Check uncertain-write recovery against the independently measured capacity records."""
import copy
import hashlib
import json
from pathlib import Path
import unittest

from tools.serve_recovery import ledger, profile_live_reuse as live


SOURCE = (Path(__file__).resolve().parents[2] /
          'docs/evidence/serve-ambiguous-write-retry-20261204/capacity-inputs.json')


class AmbiguousWriteQualification(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        raw = SOURCE.read_bytes()
        cls.capture = json.loads(raw)
        cls.digest = hashlib.sha256(raw).hexdigest()

    def observation(self, role):
        seen = copy.deepcopy(self.capture['physical_roles'][role])
        return dict(profile=role, identity=dict(binary_sha256=seen['engine'],
                    protocol_sha256=seen['protocol']),
                    environment=copy.deepcopy(self.capture['strict_leases'][role]),
                    business=dict(live=dict(acceptance_sha256=self.digest,
                        evidence_sha256={live.AMBIGUOUS_WRITE_RECEIPT: ledger.digest(seen)},
                        observation=seen)))

    def test_one_write_per_original_id_on_each_measured_role(self):
        self.assertEqual(self.digest, live.AMBIGUOUS_WRITE_ACCEPTANCE)
        for role in ('primary', 'light'):
            with self.subTest(role=role):
                seen = live.ambiguous_write_witness(self.observation(role))
                self.assertEqual(seen['capacity']['mtp_enabled'], role == 'primary')
                journal = seen['journal']
                self.assertEqual((journal['status'], journal['code'], journal['retry']),
                                 (503, 'object_commit_unknown', 'false'))
                self.assertEqual(journal['unconfirmed_posts'], 1)
                self.assertEqual(journal['remaining_blocks'], 0)
                self.assertEqual(journal['answer'], '42')
                self.assertTrue(journal['same_model'])
                ids = journal['old_and_new_read_back']
                self.assertEqual(len(set(ids)), 2)
                self.assertEqual(ids[0], journal['original_id'])

    def test_rehashed_duplicate_or_missing_readback_is_rejected(self):
        for field, value in [('unconfirmed_posts', 3), ('retry', 'true'),
                             ('same_model', False), ('old_and_new_read_back', [])]:
            with self.subTest(field=field):
                row = self.observation('primary')
                data = row['business']['live']
                data['observation']['journal'][field] = value
                data['evidence_sha256'][live.AMBIGUOUS_WRITE_RECEIPT] = ledger.digest(data['observation'])
                with self.assertRaises(ledger.LedgerError):
                    live.ambiguous_write_witness(row)

    def test_wire_evidence_binds_the_new_gateway(self):
        row = self.observation('primary')
        data = row['business']['live']
        gateway = data['observation']['ingress_sha256']
        live.verify_ingress(data, gateway, live.AMBIGUOUS_WRITE_REVIEWED['primary'])
        with self.assertRaises(ledger.LedgerError):
            live.verify_ingress(data, '0' * 64, live.AMBIGUOUS_WRITE_REVIEWED['primary'])

    def test_role_and_lease_must_be_from_the_same_process_observation(self):
        a, b = self.observation('primary'), self.observation('light')
        self.assertNotEqual(a['environment']['lease_result_sha256'], b['environment']['lease_result_sha256'])
        for key in ('profile', 'environment'):
            with self.subTest(field=key):
                row = copy.deepcopy(a)
                row[key] = b[key]
                with self.assertRaises(ledger.LedgerError):
                    live.ambiguous_write_witness(row)


class ChatKitCommitQualification(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        path = SOURCE.parents[1] / 'serve-chatkit-uncertain-retry-20261204' / 'capacity-inputs.json'
        data = path.read_bytes()
        cls.capture = json.loads(data)
        cls.acceptance = hashlib.sha256(data).hexdigest()

    def observed(self, role):
        witness = copy.deepcopy(self.capture['physical_roles'][role])
        return dict(
            profile=role,
            identity=dict(binary_sha256=witness['engine'], protocol_sha256=witness['protocol']),
            environment=copy.deepcopy(self.capture['strict_leases'][role]),
            business=dict(live=dict(
                acceptance_sha256=self.acceptance, observation=witness,
                evidence_sha256={live.CHATKIT_COMMIT_RECEIPT: ledger.digest(witness)})))

    def test_terminal_and_readback_on_each_capacity(self):
        self.assertEqual(self.acceptance, live.CHATKIT_COMMIT_ACCEPTANCE)
        for role in ('primary', 'light'):
            with self.subTest(role=role):
                row = self.observed(role)
                witness = live.chatkit_commit_witness(row)
                stream = witness['stream']
                self.assertEqual(stream['events'], ['stream_options', 'progress_update', 'error'])
                self.assertFalse(stream['allow_retry'])
                self.assertEqual((stream['confirmed_posts'], stream['lost_receipts'], stream['writes']), (1, 1, 1))
                self.assertEqual(stream['recovered_revision'], stream['original_revision'] + 1)
                self.assertTrue(stream['fsync_before_loss'] and stream['same_model'])
                self.assertEqual(stream['independent_chat'], '42')
                self.assertTrue(witness['sampled_clock_quality_open'])
                live.verify_ingress(row['business']['live'], witness['ingress_sha256'],
                                    live.CHATKIT_COMMIT_REVIEWED[role])

    def test_rehashed_wrong_outcomes_and_swapped_leases(self):
        for change in ('retry', 'double_write', 'quality', 'lease'):
            with self.subTest(change=change):
                row = self.observed('light')
                body = row['business']['live']
                witness = body['observation']
                if change == 'retry':
                    witness['stream']['allow_retry'] = True
                elif change == 'double_write':
                    witness['stream']['writes'] = 2
                elif change == 'quality':
                    witness['sampled_clock_quality_open'] = False
                else:
                    row['environment'] = self.observed('primary')['environment']
                body['evidence_sha256'][live.CHATKIT_COMMIT_RECEIPT] = ledger.digest(witness)
                with self.assertRaises(ledger.LedgerError):
                    live.chatkit_commit_witness(row)

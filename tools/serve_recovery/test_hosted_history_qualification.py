"""Check capacity-specific evidence for Responses hosted tool replay."""
import base64
import copy
import hashlib
import json
from pathlib import Path
import unittest
from unittest import mock

from tools.serve_recovery import ledger, profile_live_reuse as live, profile_mcp_codec as codec


RECEIPT = (Path(__file__).resolve().parents[2] /
           'docs/evidence/serve-hosted-tool-history-20261203/registered-base.json')


def observed(role):
    data = RECEIPT.read_bytes()
    source = json.loads(data)
    witness = source['physical_roles'][role]
    return dict(profile=role,
                identity=dict(binary_sha256=witness['engine'],
                              protocol_sha256=witness['protocol']),
                environment=source['strict_leases'][role],
                business=dict(live=dict(
                    observation=witness, acceptance_sha256=hashlib.sha256(data).hexdigest(),
                    evidence_sha256={live.HOSTED_HISTORY_RECEIPT: ledger.digest(witness)})))


class HostedHistoryQualification(unittest.TestCase):
    def test_profiles_retain_original_items_and_follow_the_real_release(self):
        for role in ('primary', 'light'):
            with self.subTest(role=role):
                value = live.hosted_history_witness(observed(role))
                self.assertEqual(value['release_answer'], str(value['observed_release']))
                self.assertEqual(value['continuation_answer'], '42')
                self.assertEqual(value['new_tool_output_items'], 0)
                self.assertEqual(value['preserved_input_items'], 7)
                self.assertEqual(value['inherited_input_items'], 9)
                self.assertEqual(value['foreign_status'], 404)
                self.assertEqual(value['invalid_statuses'], [400, 400])

    def test_recomputed_observation_hash_keeps_the_verified_semantics(self):
        for field, replacement in [('new_tool_output_items', 1),
                                   ('release_answer', 'unknown'), ('foreign_status', 200)]:
            with self.subTest(field=field):
                row = observed('primary')
                data = row['business']['live']
                data['observation'][field] = replacement
                data['evidence_sha256'][live.HOSTED_HISTORY_RECEIPT] = ledger.digest(data['observation'])
                with self.assertRaises(ValueError):
                    live.hosted_history_witness(row)

    def test_each_role_is_bound_to_its_own_lease_and_executable(self):
        row = observed('primary')
        row['environment'] = observed('light')['environment']
        with self.assertRaises(ValueError):
            live.hosted_history_witness(row)
        for item in ('protocol_sha256', 'binary_sha256'):
            row = observed('light')
            row['identity'][item] = '0' * 64
            with self.assertRaises(ValueError):
                live.hosted_history_witness(row)

    def test_primary_observation_cannot_qualify_fallback(self):
        row = observed('primary')
        row['profile'] = 'light'
        with self.assertRaises(ValueError):
            live.hosted_history_witness(row)


class ProfileHistoryEnvelope(unittest.TestCase):
    def setUp(self):
        current = observed('primary')
        current.update(format=live.HOSTED_HISTORY_RECORD, configuration={},
                       startup_memory={}, capabilities={'protocol_source_sha256': 'b' * 64})
        current['identity']['model_assets'] = {}
        prior = copy.deepcopy(current)
        prior.update(format=live.CHATKIT_HISTORY_RECORD, reused_business=dict(
            format=live.CHATKIT_HISTORY_FORMAT, previous=codec.pack({'prior': 1}),
            history={'format': live.FRAMING_FORMAT}))
        prior['capabilities']['protocol_source_sha256'] = 'a' * 64
        prior['business']['live'] = {'evidence_sha256': {}}
        self.enterContext(mock.patch.dict(live.CHATKIT_HISTORY_REVIEWED,
                                          primary=live.record_hash(prior)))
        # This fixture models a single edge. The genuine current witness is
        # included, while the capability classifier is exercised separately.
        self.enterContext(mock.patch.object(live, 'format_for', return_value=current['format']))
        self.current, self.prior = current, prior

    def test_reader_reconstructs_once_and_verifies_the_predecessor(self):
        current, prior = self.current, self.prior
        live.attach(current, prior)
        self.assertEqual(live.previous_record(current), prior)
        self.assertEqual(current['reused_business']['history'], prior['reused_business'])
        original = ledger.canonical(current)
        verify = live.validate
        ancestors = []
        report = ancestors.append
        with mock.patch.dict(live.HOSTED_HISTORY_REVIEWED, primary=live.record_hash(current)), \
             mock.patch.object(live, 'previous_record', wraps=live.previous_record) as reconstruct, \
             mock.patch.object(live, 'validate') as verify_ancestor:
            self.assertEqual(verify(current, on_verified_predecessor=report),
                             current['reused_business'])
            reconstruct.assert_called_once_with(current)
            verify_ancestor.assert_called_once_with(prior, on_verified_predecessor=report)
            self.assertEqual(ancestors, [live.record_hash(prior)])
        self.assertEqual(ledger.canonical(current), original)

    def test_alternate_compression_of_the_same_predecessor_is_rejected(self):
        current = self.current
        live.attach(current, self.prior)
        compressed = current['reused_business']['previous']
        data = bytearray(base64.b64decode(compressed['data'], validate=True))
        data[4:8] = (1).to_bytes(4, 'little')  # Change only the gzip timestamp.
        compressed['data'] = base64.b64encode(data).decode('ascii')
        self.assertEqual(live.previous_record(current), self.prior)
        with mock.patch.dict(live.HOSTED_HISTORY_REVIEWED, primary=live.record_hash(current)):
            with self.assertRaisesRegex(ledger.LedgerError, 'handoff predecessor differs'):
                live.validate(current)

    def test_registration_writer_still_packs_and_recovers_duplex_transcripts(self):
        prior = self.prior
        prior['format'] = live.AGENT_RECORD_FORMAT
        from tools.serve_recovery import profile_duplex_reuse
        transcript = ['t' * profile_duplex_reuse.MIN_TEXT] * 2
        prior['business']['realtime_duplex'] = transcript
        current = copy.deepcopy(prior)
        current['format'] = live.REGISTRATION_RECORD
        current['capabilities'].update(protocol_source_sha256='b' * 64,
                                       agent_registration=live.REGISTRATION_CAPABILITY)
        current['business']['live']['evidence_sha256'] = {
            'registration.json': '1' * 64, 'interruption.json': '2' * 64}
        with mock.patch.dict(live.REFRESH_REVIEWED, primary=live.record_hash(prior)):
            live.attach(current, prior)
        self.assertEqual(live.previous_record(current), prior)
        self.assertEqual(prior['business']['realtime_duplex'], transcript)
        self.assertEqual(current['business']['realtime_duplex']['strings'], [transcript[0]])

"""Check the authenticated host-memory resource observation for each capacity."""
import hashlib
import json
from pathlib import Path
import unittest

from tools.serve_recovery import ledger, profile_live_reuse as live


RECEIPT = (Path(__file__).resolve().parents[2] /
           'docs/evidence/serve-model-asset-headroom-20261203/registered-base.json')


def observed(role):
    data = RECEIPT.read_bytes()
    witness = json.loads(data)['roles'][role]
    saved = dict(observation=witness, acceptance_sha256=hashlib.sha256(data).hexdigest(),
                 evidence_sha256={live.ASSET_MEMORY_RECEIPT: ledger.digest(witness)})
    return dict(profile=role, business=dict(live=saved),
                identity=dict(binary_sha256=witness['engine'], protocol_sha256=witness['protocol']),
                environment=dict(lease_result_sha256=witness['lease_sha256']))


class AssetMemoryQualification(unittest.TestCase):
    def test_accepted_roles_cover_both_failure_points_and_real_recovery(self):
        for role in ('primary', 'light'):
            with self.subTest(role=role):
                witness = live.asset_memory_witness(observed(role))
                failure = witness['resource_failure']
                self.assertEqual(failure['http'], 503)
                self.assertEqual(failure['code'], 'asr_resource_exhausted')
                self.assertEqual(failure['device_bytes'], 0)
                self.assertTrue(witness['same_pid_ready'])
                self.assertEqual(witness['ordinary_chat'], '42')
                self.assertEqual(witness['recovered_transcription'], '甚至出现交易几乎停滞的情况。')
                self.assertGreater(witness['recovered_device_bytes'], 1 << 30)
                self.assertEqual(witness['oom'], 0)
        primary = live.asset_memory_witness(observed('primary'))
        light = live.asset_memory_witness(observed('light'))
        self.assertEqual(primary['pressure_timing'], 'before_request')
        self.assertIsNone(primary['direct_weight_read'])
        self.assertEqual(light['pressure_timing'], 'during_direct_weight_transfer')
        self.assertTrue(light['direct_weight_read']['direct'])
        self.assertGreaterEqual(light['direct_weight_read']['read_delta'], 32 << 20)

    def test_changing_the_transfer_and_rehashing_local_data_fails(self):
        row = observed('light')
        saved = row['business']['live']
        saved['observation']['direct_weight_read']['read_delta'] = 0
        saved['evidence_sha256'][live.ASSET_MEMORY_RECEIPT] = ledger.digest(saved['observation'])
        with self.assertRaises(ValueError):
            live.asset_memory_witness(row)

    def test_evidence_is_bound_to_its_role_binary_protocol_and_lease(self):
        for section, name in [('environment', 'lease_result_sha256'),
                              ('identity', 'binary_sha256'), ('identity', 'protocol_sha256')]:
            with self.subTest(field=name):
                row = observed('primary')
                row[section][name] = '0' * 64
                with self.assertRaises(ValueError):
                    live.asset_memory_witness(row)
        row = observed('light')
        row['profile'] = 'primary'
        with self.assertRaises(ValueError):
            live.asset_memory_witness(row)

    def test_replacement_cannot_borrow_another_role_or_drop_the_predecessor(self):
        receipts = {live.ASSET_MEMORY_RECEIPT: live.ASSET_MEMORY_WITNESSES['primary']}
        for history in (receipts, {**receipts, live.CHATKIT_LIMIT_RECEIPT:
                                   live.CHATKIT_LIMIT_WITNESSES['light']}):
            with self.subTest(history=history):
                with self.assertRaises(ValueError):
                    live.format_for({}, history)

    def test_replaced_gateway_and_receipt_are_rejected(self):
        row = observed('light')
        saved = row['business']['live']
        live.verify_ingress(saved, saved['observation']['ingress'], live.ASSET_MEMORY_REVIEWED['light'])
        with self.assertRaises(ValueError):
            live.verify_ingress(saved, '0' * 64, live.ASSET_MEMORY_REVIEWED['light'])
        saved['acceptance_sha256'] = 'f' * 64
        with self.assertRaises(ValueError):
            live.asset_memory_witness(row)


if __name__ == '__main__':
    unittest.main()

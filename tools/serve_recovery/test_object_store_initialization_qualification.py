"""Bind each capacity's storage observations to its original native process and strict lease."""
import copy
import hashlib
import json
from pathlib import Path
import unittest

from tools.serve_recovery import ledger, profile_live_reuse as live


EVIDENCE = (Path(__file__).resolve().parents[2] /
            'docs/evidence/serve-object-store-initialization-20261204/capacity-inputs.json')


class ObjectStoreInitializationQualification(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        raw = EVIDENCE.read_bytes()
        cls.source = json.loads(raw)
        cls.source_hash = hashlib.sha256(raw).hexdigest()

    def observation(self, role):
        witness = copy.deepcopy(self.source['physical_roles'][role])
        return dict(profile=role,
                    identity=dict(binary_sha256=witness['engine'],
                                  protocol_sha256=witness['protocol']),
                    environment=copy.deepcopy(self.source['strict_leases'][role]),
                    business=dict(live=dict(
                        observation=witness, acceptance_sha256=self.source_hash,
                        evidence_sha256={live.STORE_INITIALIZATION_RECEIPT: ledger.digest(witness)})))

    def test_both_roles_recover_real_storage_on_the_same_live_model(self):
        self.assertEqual(self.source_hash, live.STORE_INITIALIZATION_ACCEPTANCE)
        for role in ('primary', 'light'):
            with self.subTest(role=role):
                witness = live.store_initialization_witness(self.observation(role))
                self.assertEqual(witness['capacity']['mtp_enabled'], role == 'primary')
                self.assertEqual(witness['observed_registered_prompt_limit'], 4096)
                storage = witness['storage']
                self.assertEqual(storage['volume_bytes'], 4 << 20)
                self.assertTrue(storage['service_remained_ready'])
                self.assertTrue(storage['one_model_across_recovery'])
                self.assertTrue(storage['conversation_reread'])
                self.assertTrue(storage['stored_response_reread'])
                self.assertEqual((storage['chat_answer'], storage['stored_answer']), ('42', '42'))
                self.assertEqual((storage['sdk_requests'], storage['generations']), (6, 2))
                self.assertEqual(storage['probes'][-1], dict(status=404, code='object_not_found'))

    def test_primary_business_and_later_discovery_have_independent_evidence(self):
        primary = live.store_initialization_witness(self.observation('primary'))
        light = live.store_initialization_witness(self.observation('light'))
        self.assertNotEqual(primary['lease_sha256'], light['lease_sha256'])
        self.assertEqual(primary['configuration_lease_sha256'], light['lease_sha256'])
        self.assertEqual(light['configuration_lease_sha256'], light['lease_sha256'])
        self.assertEqual(primary['business_registered_revision'], 672)
        self.assertEqual(primary['configuration_registered_revision'], 674)
        self.assertEqual(light['business_registered_revision'], 674)
        self.assertEqual(self.source['measurement']['primary_declaration_only_model_starts'], 1)

    def test_rehashing_a_fabricated_storage_recovery_is_rejected(self):
        for field in ('one_model_across_recovery', 'stored_response_reread', 'service_remained_ready'):
            with self.subTest(field=field):
                row = self.observation('light')
                evidence = row['business']['live']
                evidence['observation']['storage'][field] = False
                evidence['evidence_sha256'][live.STORE_INITIALIZATION_RECEIPT] = ledger.digest(evidence['observation'])
                with self.assertRaises(ledger.LedgerError):
                    live.store_initialization_witness(row)

    def test_capacity_and_business_lease_cannot_be_swapped(self):
        for field in ('profile', 'environment', 'identity'):
            with self.subTest(field=field):
                row = self.observation('primary')
                if field == 'identity':
                    row[field]['binary_sha256'] = '0' * 64
                else:
                    row[field] = self.observation('light')[field]
                with self.assertRaises(ledger.LedgerError):
                    live.store_initialization_witness(row)


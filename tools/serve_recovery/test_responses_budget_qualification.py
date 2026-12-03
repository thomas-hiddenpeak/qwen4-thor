"""Check that each rollback profile describes its own measured Responses contracts."""
import copy
import hashlib
import json
from pathlib import Path
import unittest

from tools.serve_recovery import ledger
from tools.serve_recovery import profile_live_reuse as live


RECEIPT = (Path(__file__).resolve().parents[2] /
           'docs/evidence/serve-responses-budget-fields-20261204/capacity-inputs.json')


def observed(source, role):
    witness = copy.deepcopy(source['physical_roles'][role])
    return dict(profile=role,
                identity=dict(binary_sha256=witness['engine'],
                              protocol_sha256=witness['protocol']),
                environment=source['strict_leases'][role],
                business=dict(live=dict(
                    observation=witness, acceptance_sha256=live.RESPONSES_BUDGET_ACCEPTANCE,
                    evidence_sha256={live.RESPONSES_BUDGET_RECEIPT: ledger.digest(witness)})))


class ResponsesBudgetQualification(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.raw = RECEIPT.read_bytes()
        cls.source = json.loads(cls.raw)

    def test_capacity_records_refer_to_one_observed_lease(self):
        self.assertEqual(hashlib.sha256(self.raw).hexdigest(), live.RESPONSES_BUDGET_ACCEPTANCE)
        joint = self.source['joint_lease']
        self.assertEqual((joint['starts'], joint['distinct_leases']), (2, 1))
        for role in ('primary', 'light'):
            with self.subTest(role=role):
                value = live.responses_budget_witness(observed(self.source, role))
                self.assertEqual(value['lease_sha256'], joint['sha256'])
                self.assertEqual(value['capacity']['mtp_enabled'], role == 'primary')
                self.assertEqual((value['generated_answer'], value['stored_items']), ('42', 3))
                self.assertEqual(value['retained_input_tokens'], 96)
                self.assertEqual(value['errors']['input_count']['param'], 'input')
                self.assertEqual(value['errors']['chat']['param'], 'messages')
                self.assertEqual(value['errors']['output_limit']['param'], 'max_output_tokens')

    def test_rehashed_wrong_field_does_not_match_the_real_client(self):
        for role in ('primary', 'light'):
            with self.subTest(role=role):
                value = observed(self.source, role)
                evidence = value['business']['live']
                witness = evidence['observation']
                witness['errors']['active']['param'] = 'messages'
                evidence['evidence_sha256'][live.RESPONSES_BUDGET_RECEIPT] = ledger.digest(witness)
                with self.assertRaises(ledger.LedgerError):
                    live.responses_budget_witness(value)

    def test_the_probe_limit_cannot_be_claimed_as_the_registered_limit(self):
        for role in ('primary', 'light'):
            with self.subTest(role=role):
                value = observed(self.source, role)
                evidence = value['business']['live']
                witness = evidence['observation']
                self.assertEqual((witness['observed_registered_prompt_limit'],
                                  witness['context_tokens'], witness['isolated_probe_prompt_limit']),
                                 (4096, 8192, 16384))
                witness['observed_registered_prompt_limit'] = witness['isolated_probe_prompt_limit']
                evidence['evidence_sha256'][live.RESPONSES_BUDGET_RECEIPT] = ledger.digest(witness)
                with self.assertRaises(ledger.LedgerError):
                    live.responses_budget_witness(value)

    def test_a_shared_lease_does_not_interchange_capacities(self):
        for source, target in [('primary', 'light'), ('light', 'primary')]:
            with self.subTest(role=source):
                value = observed(self.source, source)
                value['profile'] = target
                with self.assertRaises(ledger.LedgerError):
                    live.responses_budget_witness(value)

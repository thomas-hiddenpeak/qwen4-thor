"""Bind registered MCP qualifications to the observed client, role and lease."""
import copy
import hashlib
import json
from pathlib import Path
import unittest

from tools.serve_recovery import ledger, profile_live_reuse as live


EVIDENCE = Path(__file__).resolve().parents[2] / (
    'docs/evidence/serve-chatkit-registered-mcp-20261202/business.json')


def record(role):
    observed = json.loads(EVIDENCE.read_bytes())['roles'][role]
    return dict(profile=role,
                identity=dict(binary_sha256=observed['engine'],
                              protocol_sha256=observed['protocol']),
                environment=dict(lease_result_sha256=observed['lease_sha256']),
                business=dict(live=dict(
                    acceptance_sha256=live.WORKFLOW_MCP_ACCEPTANCE,
                    evidence_sha256={live.WORKFLOW_MCP_RECEIPT: ledger.digest(observed)},
                    observation=observed)))


class WorkflowMcpQualificationTest(unittest.TestCase):
    def test_real_calls_and_owner_checks_belong_to_each_serving_role(self):
        self.assertEqual(hashlib.sha256(EVIDENCE.read_bytes()).hexdigest(),
                         live.WORKFLOW_MCP_ACCEPTANCE)
        for role, other in [('primary', 'light'), ('light', 'primary')]:
            with self.subTest(role=role):
                value = record(role)
                observed = live.workflow_mcp_witness(value)
                self.assertEqual(observed['mtp_enabled'], role == 'primary')
                self.assertEqual(observed['peer']['tool_calls'], 2)
                self.assertEqual(observed['peer']['linked_resource_reads'], 2)
                self.assertEqual(observed['browser']['revoked_status'], 404)
                with self.assertRaises(ledger.LedgerError):
                    live.workflow_mcp_witness(dict(value, profile=other))

    def test_rehashing_a_changed_answer_or_revocation_cannot_qualify_it(self):
        for key, replacement in [('revoked_status', 200), ('agent_answer', 'unverified'),
                                 ('browser_tool_callbacks', 1)]:
            with self.subTest(key=key):
                value = record('primary')
                source = value['business']['live']
                source['observation']['browser'][key] = replacement
                source['evidence_sha256'][live.WORKFLOW_MCP_RECEIPT] = ledger.digest(
                    source['observation'])
                with self.assertRaises(ledger.LedgerError):
                    live.workflow_mcp_witness(value)

    def test_lease_engine_and_issued_predecessor_are_required(self):
        value = record('light')
        for section, key in [('environment', 'lease_result_sha256'),
                             ('identity', 'binary_sha256'), ('identity', 'protocol_sha256')]:
            other = copy.deepcopy(value)
            other[section][key] = '0' * 64
            with self.assertRaises(ledger.LedgerError):
                live.workflow_mcp_witness(other)
        caps = {'chatkit': {'workflow_mcp': live.WORKFLOW_MCP}}
        for proofs in ({}, value['business']['live']['evidence_sha256']):
            with self.assertRaises(ledger.LedgerError):
                live.format_for(caps, proofs)

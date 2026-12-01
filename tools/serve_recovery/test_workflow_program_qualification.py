"""Qualify the application program that the client actually resumed."""
import copy
import hashlib
import json
from pathlib import Path
import unittest

from tools.serve_recovery import ledger, profile_live_reuse as live


EVIDENCE = Path(__file__).resolve().parents[2] / 'docs/evidence'
PROGRAM = EVIDENCE / 'serve-application-programs-20261202/business.json'
DIRECT = EVIDENCE / 'serve-chatkit-registered-mcp-20261202/business.json'


def record(role):
    observed = json.loads(PROGRAM.read_bytes())['roles'][role]
    return dict(profile=role,
                identity=dict(binary_sha256=observed['engine'], protocol_sha256=observed['protocol']),
                environment=dict(lease_result_sha256=observed['lease_sha256']),
                business=dict(live=dict(acceptance_sha256=live.WORKFLOW_PROGRAM_ACCEPTANCE,
                    evidence_sha256={live.WORKFLOW_PROGRAM_RECEIPT: ledger.digest(observed)}, observation=observed)))


class ApplicationProgramQualificationTest(unittest.TestCase):
    def test_actual_continuations_match_their_own_role_and_lease(self):
        self.assertEqual(hashlib.sha256(PROGRAM.read_bytes()).hexdigest(), live.WORKFLOW_PROGRAM_ACCEPTANCE)
        for role, other in [('primary', 'light'), ('light', 'primary')]:
            with self.subTest(role=role):
                row = record(role)
                observed = live.workflow_program_witness(row)
                self.assertEqual(observed['mcp_calls'], 2)
                self.assertEqual(observed['linked_reads'], 2)
                self.assertEqual(observed['agent']['status'], 'completed')
                self.assertNotEqual(observed['nested']['agent']['mcp'], observed['nested']['browser']['mcp'])
                with self.assertRaises(ledger.LedgerError):
                    live.workflow_program_witness(dict(row, profile=other))
                row['environment']['lease_result_sha256'] = '0' * 64
                with self.assertRaises(ledger.LedgerError):
                    live.workflow_program_witness(row)

    def test_genuine_direct_mcp_or_recomputed_wrong_caller_cannot_qualify_a_program(self):
        row = record('primary')
        wrong = copy.deepcopy(row['business']['live']['observation'])
        wrong['nested']['browser']['mcp'] = wrong['nested']['agent']['mcp']
        previous = json.loads(DIRECT.read_bytes())['roles']['primary']
        for observation in (previous, wrong):
            source = row['business']['live']
            source['observation'] = observation
            source['evidence_sha256'][live.WORKFLOW_PROGRAM_RECEIPT] = ledger.digest(observation)
            with self.assertRaises(ledger.LedgerError):
                live.workflow_program_witness(row)

    def test_partial_browser_or_agent_declarations_cannot_select_a_format(self):
        scope = dict(tool_choice_id='programmatic_tool_calling', children=['function', 'mcp'])
        browser = dict(grant_scope='project_user_workflow', workflow_mcp=live.WORKFLOW_MCP,
                       workflow_programmatic_tools=scope)
        old = ['function', 'mcp', 'tool_search', 'web_search', 'automations']
        sessions = dict(tool_types=old + ['programmatic_tool_calling'])
        target = dict(chatkit=browser, agent_sessions=sessions)
        earlier = live.prior_workflow_program_tools(target)
        self.assertEqual(earlier['agent_sessions']['tool_types'], old)
        self.assertEqual(earlier['chatkit']['workflow_mcp'], live.WORKFLOW_MCP)
        self.assertNotIn('workflow_programmatic_tools', earlier['chatkit'])
        for caps in (dict(agent_sessions=sessions), dict(chatkit=browser),
                     dict(target, chatkit=dict(browser, workflow_programmatic_tools=dict(scope, children=['shell'])))):
            self.assertIsNone(live.prior_workflow_program_tools(caps))
            with self.assertRaises(ledger.LedgerError):
                live.format_for(caps)
        for receipts in ({}, {live.WORKFLOW_PROGRAM_RECEIPT: live.WORKFLOW_PROGRAM_WITNESSES['primary']}):
            with self.assertRaises(ledger.LedgerError):
                live.format_for(target, receipts)

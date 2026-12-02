"""Bind signed browser delegation, history and the GPU lease to the issued role."""
import hashlib
import json
from pathlib import Path
import unittest

from tools.serve_recovery import ledger, profile_live_reuse as live


PROOF = (Path(__file__).resolve().parents[2] /
         'docs/evidence/serve-chatkit-agent-workflow-20261203/business.json')


def capacity(role):
    raw = PROOF.read_bytes()
    observed = json.loads(raw)['roles'][role]
    return dict(profile=role,
                identity=dict(binary_sha256=observed['engine'], protocol_sha256=observed['protocol']),
                environment=dict(lease_result_sha256=observed['lease_sha256']),
                business=dict(live=dict(observation=observed,
                    acceptance_sha256=hashlib.sha256(raw).hexdigest(),
                    evidence_sha256={live.CHATKIT_DELEGATION_RECEIPT: ledger.digest(observed)})))


class SignedChatKitWorkflow(unittest.TestCase):
    def test_both_roles_bind_parent_and_child_business(self):
        for role in ('primary', 'light'):
            with self.subTest(role=role):
                observed = live.chatkit_delegation_witness(capacity(role))
                turns = observed['turns']
                self.assertEqual(turns['first']['actions'], ['spawn_agent', 'wait_agent'])
                for label in ('follow', 'retry'):
                    self.assertEqual(turns[label]['actions'], ['followup_task', 'wait_agent'])
                    self.assertEqual(turns[label]['child_text'], ['663'])
                self.assertNotEqual(turns['follow']['response'], turns['retry']['response'])
                self.assertEqual(turns['ordinary']['actions'], [])
                self.assertEqual(turns['ordinary']['root_text'], 'STOPPED')

    def test_changed_child_transcript_cannot_be_self_certified(self):
        value = capacity('primary')
        saved = value['business']['live']
        saved['observation']['turns']['retry']['child_text'] = ['662']
        saved['evidence_sha256'][live.CHATKIT_DELEGATION_RECEIPT] = ledger.digest(saved['observation'])
        with self.assertRaises(ValueError):
            live.chatkit_delegation_witness(value)

    def test_package_requires_the_ingress_that_served_the_workflow(self):
        for role in ('primary', 'light'):
            saved = capacity(role)['business']['live']
            with self.subTest(role=role):
                live.verify_ingress(saved, saved['observation']['ingress'], live.CHATKIT_DELEGATION_REVIEWED[role])
                with self.assertRaises(ValueError):
                    live.verify_ingress(saved, '0' * 64, live.CHATKIT_DELEGATION_REVIEWED[role])

    def test_lease_and_worker_role_cannot_be_transposed(self):
        for field, key in [('identity', 'binary_sha256'), ('identity', 'protocol_sha256'),
                           ('environment', 'lease_result_sha256')]:
            with self.subTest(field=key):
                value = capacity('light')
                value[field][key] = '0' * 64
                with self.assertRaises(ValueError):
                    live.chatkit_delegation_witness(value)
        value = capacity('light')
        value['profile'] = 'primary'
        with self.assertRaises(ValueError):
            live.chatkit_delegation_witness(value)

    def test_explicit_browser_proof_requires_its_same_role_predecessor(self):
        receipt = {live.CHATKIT_DELEGATION_RECEIPT: live.CHATKIT_DELEGATION_WITNESSES['primary']}
        for receipts in (receipt, dict(receipt, **{live.ASYNC_POOL_RECEIPT: live.ASYNC_POOL_WITNESSES['light']})):
            with self.subTest(receipts=receipts), self.assertRaises(ValueError):
                live.format_for({}, receipts)


if __name__ == '__main__':
    unittest.main()

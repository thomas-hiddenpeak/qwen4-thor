"""Check that the Evals capacity reader binds customer results to the serving payload."""
import copy
import json
from pathlib import Path
import unittest

from tools.serve_recovery import profile_live_reuse as live


ROOT = Path(__file__).resolve().parents[2] / 'docs/evidence/serve-eval-score-range-20261207'


class EvalScoreQualification(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.report = json.loads((ROOT / 'capacity.json').read_bytes())
        cls.handoff = json.loads((ROOT / 'handoff.json').read_bytes())

    def record(self, role):
        obs = copy.deepcopy(self.report['roles'][role])
        return dict(profile=role, identity=dict(binary_sha256=obs['engine'],
                        protocol_sha256=obs['protocol']),
                    environment=dict(lease_result_sha256=obs['lease_sha256']),
                    business=dict(live=dict(observation=obs,
                        acceptance_sha256=self.report['evidence_sha256'],
                        evidence_sha256={live.EVAL_SCORE_RANGE_RECEIPT:
                                         live.EVAL_SCORE_RANGE_WITNESSES[role]})))

    def test_shared_grades_same_public_rows_and_predecessor_admission(self):
        for role, rows in [('primary', 'primary_first'), ('light', 'light_completed')]:
            obs = live.eval_score_range_witness(self.record(role))
            customer = obs['customer']
            self.assertEqual(customer['first_rows'], self.handoff['shared'][rows])
            self.assertEqual(customer['run'], self.handoff['shared']['run'])
            self.assertEqual(customer['new_invalid_range_http'], 400)
            self.assertEqual(customer['prior_invalid_range_http'], 201)
            self.assertEqual(self.report['profile_digests'][role], live.EVAL_SCORE_RANGE_REVIEWED[role])
        self.assertEqual(self.handoff['shared']['counts'],
                         dict(total=4, passed=2, failed=2, errored=0))

    def test_substitution_of_results_program_or_capacity_fails(self):
        for field in ('result', 'engine', 'role', 'lease', 'receipt'):
            with self.subTest(field=field):
                row = self.record('primary')
                if field == 'result':
                    row['business']['live']['observation']['customer']['first_rows'][0]['scores'][0] = 2
                elif field == 'engine':
                    row['identity']['binary_sha256'] = self.report['prior_engine']
                elif field == 'role':
                    row['profile'] = 'light'
                elif field == 'lease':
                    row['environment']['lease_result_sha256'] = '0' * 64
                else:
                    row['business']['live']['evidence_sha256'].clear()
                with self.assertRaises(ValueError):
                    live.eval_score_range_witness(row)

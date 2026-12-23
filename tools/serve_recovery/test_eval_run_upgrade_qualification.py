"""Verify measured admission and durable jobs on both sides of a real upgrade."""
import copy
import json
from pathlib import Path
import unittest

from tools.serve_recovery import profile_live_reuse as live


ROOT = Path(__file__).resolve().parents[2] / 'docs/evidence/serve-eval-score-range-20261207'


class EvalRunUpgradeQualification(unittest.TestCase):
    def check_record(self, artifact, label, witness, receipt, witnesses):
        qualification = json.loads((ROOT / artifact).read_bytes())
        handoff = json.loads((ROOT / 'upgrade.json').read_bytes())
        for role in ('primary', 'light'):
            obs = copy.deepcopy(qualification['roles'][role])
            value = dict(profile=role, identity=dict(binary_sha256=obs['engine'],
                             protocol_sha256=obs['protocol']),
                         environment=dict(lease_result_sha256=obs['lease_sha256']),
                         business=dict(live=dict(observation=obs,
                             acceptance_sha256=qualification['evidence_sha256'],
                             evidence_sha256={receipt: witnesses[role]})))
            customer = witness(value)['customer']
            self.assertEqual(customer['role'], label + role)
            self.assertEqual(customer['historical_digest'], handoff['legacy_definition_sha256'])
            self.assertEqual(customer['historical_invalid_run'], 400)
            self.assertEqual(customer['foreign_client'], 404)
            self.assertEqual(customer['error_field'], 'testing_criteria[1].range')
            customer['historical_invalid_run'] = 201
            with self.assertRaises(ValueError):
                witness(value)

    def test_independently_retained_native_program(self):
        self.check_record('eval-run-admission-capacity.json', 'retained-',
                          live.eval_run_admission_witness, live.EVAL_RUN_ADMISSION_RECEIPT,
                          live.EVAL_RUN_ADMISSION_WITNESSES)

    def test_primary_program_with_frozen_ranges(self):
        self.check_record('eval-run-frozen-range-capacity.json', '',
                          live.eval_run_frozen_range_witness, live.EVAL_RUN_FROZEN_RANGE_RECEIPT,
                          live.EVAL_RUN_FROZEN_RANGE_WITNESSES)

    def test_both_directions_settle_the_original_project_rows(self):
        handoff = json.loads((ROOT / 'upgrade.json').read_bytes())
        for name, size, scale in [('first', 4, [0, 1]), ('second', 3, None)]:
            job = handoff['jobs'][name]
            self.assertEqual(job['first_status'], 'in_progress')
            self.assertLess(job['first_count'], size)
            self.assertEqual(job['final_count'], size)
            self.assertEqual(job['invocations'], 2 * size)
            self.assertEqual(job['submitted_private_range'], scale)
        self.assertEqual(handoff['new_runs_for_legacy_invalid_definition'], 0)

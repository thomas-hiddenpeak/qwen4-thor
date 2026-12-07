"""Check that each Evals release only accepts its own measured parent and capacity."""
import copy
import gzip
import hashlib
import json
from pathlib import Path
import unittest

from tools.serve_recovery import profile_live_reuse as live


EVIDENCE = (Path(__file__).resolve().parents[2] /
            'docs/evidence/serve-eval-label-selection-20261207')


def load(name):
    return json.loads((EVIDENCE / name).read_bytes())


class LabelQualification(unittest.TestCase):
    def test_measured_parent_and_capacity(self):
        observations = load('profile-observations.json')
        pairs = [('candidate', live.EVAL_LABEL_PRIMARY_RECORD,
                  live.EVAL_RUN_FROZEN_RANGE_RECORD),
                 ('retained', live.EVAL_LABEL_RETAINED_RECORD,
                  live.EVAL_RUN_ADMISSION_RECORD)]
        for slot, record, parent in pairs:
            receipt, pins, accepted, predecessor, _, _ = live.EVAL_LABEL_PREDECESSORS[record]
            self.assertEqual(predecessor, parent)
            self.assertEqual(accepted, observations[slot]['acceptance_sha256'])
            for role, obs in observations[slot]['roles'].items():
                with self.subTest(program=slot, capacity=role):
                    value = dict(format=record, profile=role, identity=dict(
                        binary_sha256=obs['engine'], protocol_sha256=obs['protocol']),
                        environment=dict(lease_result_sha256=obs['lease_sha256']),
                        business=dict(live=dict(observation=obs, acceptance_sha256=accepted,
                                                evidence_sha256={receipt: pins[role]})))
                    self.assertEqual(live.eval_label_witness(value)['customer']['peer'], 404)
                    altered = copy.deepcopy(value)
                    altered['business']['live']['observation']['customer']['historical_invalid_run'] = 201
                    with self.assertRaises(ValueError):
                        live.eval_label_witness(altered)
                    other = 'light' if role == 'primary' else 'primary'
                    with self.assertRaises(ValueError):
                        live.eval_label_witness(dict(value, profile=other))

    def test_partial_run_and_recovered_grades(self):
        report = load('capacities.json')
        raw = (EVIDENCE / 'capacity-wire.json.gz').read_bytes()
        self.assertEqual(hashlib.sha256(raw).hexdigest(), report['archived_wire_sha256'])
        wires = json.loads(gzip.decompress(raw))
        interrupted, resumed = report['interrupted'], report['resumed']
        self.assertEqual((interrupted['status'], interrupted['completed_rows']), ('COMMAND_FAILED', 1))
        self.assertEqual(interrupted['job_id'], resumed['original_job_id'])
        self.assertEqual(interrupted['preserved_item_id'], resumed['retained_first_grade'])
        self.assertEqual(resumed['scores'], [1, 0])
        self.assertEqual(resumed['independent_empty_passing_result']['score'], 0)
        seen = {r['trace'] for phase in wires.values() for r in phase['requests']}
        self.assertEqual(len(seen), interrupted['sdk_requests'] + resumed['sdk_requests'])
        for role in ('primary', 'light', 'retained-primary', 'retained-light'):
            run_path = '/v1/evals/' + report['invalid_definition'] + '/runs'
            self.assertTrue(any(r['path'] == run_path and r['tenant'] == 'owner'
                                and r['status'] == 400
                                and r['reply']['error']['param'] == 'testing_criteria[0].passing_labels'
                                for r in wires[role]['requests']))

    def test_both_distributions_ship_the_qualified_readers(self):
        report = load('sealed-clients.json')
        first, second = (report['packages'][k] for k in ('candidate', 'retained'))
        self.assertNotEqual(first['manifest_sha256'], second['manifest_sha256'])
        self.assertEqual(first['installed_readers'], second['installed_readers'])
        self.assertEqual(len(first['installed_readers']), 4)
        signed = EVIDENCE.parent / 'serve-eval-client-contract-20261207/client-files.sha256'
        files = dict(line.split(maxsplit=1)[::-1] for line in signed.read_text().splitlines())
        self.assertEqual(first['installed_readers'], files)
        self.assertEqual(first['replayed_pages'], second['replayed_pages'])
        self.assertEqual(set(first['replayed_pages'].values()), {2})
        self.assertEqual(len(first['replayed_pages']), 6)

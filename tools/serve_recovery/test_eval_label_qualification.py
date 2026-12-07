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
        files = {}
        for line in signed.read_text().splitlines():
            digest, path = line.split()
            files[path] = digest
        self.assertEqual(first['installed_readers'], files)
        self.assertEqual(first['replayed_pages'], second['replayed_pages'])
        self.assertEqual(set(first['replayed_pages'].values()), {2})
        self.assertEqual(len(first['replayed_pages']), 6)

    def test_retained_switch_preserves_records_and_exposes_old_admission(self):
        result = load('eval-label-retained-managed.json')
        raw = (EVIDENCE / 'eval-label-retained-switch-wire.json.gz').read_bytes()
        self.assertEqual(hashlib.sha256(raw).hexdigest(), result['wire_sha256'])
        phases = json.loads(gzip.decompress(raw))
        rows = result['completed_records']['rows']
        self.assertEqual(len(rows), 3)
        seen = set()
        for phase, batch in phases.items():
            self.assertEqual(batch['rows'], rows)
            events = batch['requests']
            seen.update(r['id'] for r in events)
            self.assertTrue(any(r['tenant'] == 'peer' and r['status'] == 404 for r in events))
            creates = [r['status'] for r in events
                       if (r['method'], r['path']) == ('POST', '/v1/evals')]
            self.assertEqual(creates, [201 if phase == 'fallback' else 400])
        self.assertTrue(result['same_guardian'] and result['consumed'])
        self.assertEqual(len(seen), result['sdk_requests'])
        self.assertEqual(phases['fallback']['release_answer'], '702')
        first = load('retained-switch-first-attempt.json')
        self.assertEqual(first['status'], 'COMMAND_FAILED')
        self.assertIsNone(first['fallback_chat']['received_content'])
        self.assertFalse(first['fallback_chat']['raw_http_body_retained'])

    def test_issued_pair_recovers_the_same_rows_and_rejects_both_invalid_requests(self):
        result = load('eval-label-primary-managed.json')
        issued = load('issued.json')
        publication = issued['publication']
        capacity = load('eval-label-primary-control-capacity.json')
        retained = load('eval-label-retained-managed.json')
        self.assertEqual(publication['primary'], result['primary_manifest'])
        self.assertEqual(publication['primary'], capacity['manifest'])
        self.assertEqual(publication['fallback'], result['fallback_manifest'])
        self.assertEqual(publication['fallback'], retained['primary_manifest'])
        self.assertNotEqual(publication['primary'], capacity['superseded_primary_manifest'])
        self.assertEqual(publication['engine'], result['programs']['primary'])
        self.assertEqual(issued['automatic_fallback_native'], result['programs']['fallback'])
        self.assertNotEqual(result['programs']['primary'], result['programs']['fallback'])
        self.assertEqual(issued['recovery_preparation']['qualified_root'], publication['primary'])
        self.assertEqual(issued['recovery_preparation']['original_root'],
                         capacity['superseded_primary_manifest'])
        self.assertEqual((publication['desired'], publication['model_starts']), ('STOPPED', 0))

        raw = (EVIDENCE / 'eval-label-primary-switch-wire.json.gz').read_bytes()
        self.assertEqual(hashlib.sha256(raw).hexdigest(), result['wire_sha256'])
        phases = json.loads(gzip.decompress(raw))
        expected = result['completed_records']
        self.assertEqual(expected, retained['completed_records'])
        self.assertEqual(len(expected['rows']), 3)
        self.assertTrue(result['same_guardian'] and result['consumed'])
        self.assertEqual((result['model_starts'], result['sdk_requests']), (2, 17))
        trace_ids = set()
        outputs = {}
        for role in ('primary', 'fallback'):
            with self.subTest(role=role):
                events = phases[role]['requests']
                trace_ids.update(event['id'] for event in events)
                self.assertEqual(phases[role]['runs'], expected['runs'])
                self.assertEqual(phases[role]['rows'], expected['rows'])
                outputs[role] = [row for event in events if event['path'].endswith('/output_items')
                                 for row in event['reply']['data']]
                self.assertEqual([row['id'] for row in outputs[role]], expected['rows'])
                self.assertTrue(any(r['tenant'] == 'peer' and r['status'] == 404 for r in events))
                paths = ('/v1/evals', f"/v1/evals/{expected['evaluation']}/runs")
                for path in paths:
                    event, = [r for r in events if (r['method'], r['path']) == ('POST', path)]
                    self.assertEqual(event['status'], 400)
                    self.assertEqual(event['reply']['error']['param'], 'testing_criteria[0].passing_labels')
        self.assertEqual(outputs['primary'], outputs['fallback'])
        self.assertEqual(len(trace_ids), result['sdk_requests'])
        self.assertEqual(phases['fallback']['release_answer'], '702')

        replay = load('managed-client-replay.json')
        self.assertEqual(replay['capture_sha256'], result['wire_sha256'])
        self.assertEqual(replay['graded_rows'], expected['rows'])
        self.assertEqual((replay['new_model_starts'], replay['new_http_requests_to_device']), (0, 0))
        for role, counts in replay['validated_versions'].items():
            self.assertEqual(replay['package_manifests'][role], publication[role])
            self.assertEqual(set(counts), {
                'python-2.8.1', 'python-2.33.0', 'python-3.42.1', 'python-3.55.1',
                'node-6.34.0', 'node-7.47.0'})
            for values in counts.values():
                self.assertEqual(values, {'typed': 5, 'bad_request': 2, 'not_found': 1})
        for name, digest in replay['drivers'].items():
            self.assertEqual(hashlib.sha256((EVIDENCE / name).read_bytes()).hexdigest(), digest)

    def test_two_real_payloads_exceeded_the_existing_preparation_deadline(self):
        record = load('preparation.json')
        failed = record['failed_attempt']
        self.assertEqual(failed['status'], 'COMMAND_FAILED')
        self.assertEqual(failed['observed_model_pids'], [])
        self.assertGreater(failed['observed_prepare_timeouts'], 0)
        self.assertGreater(record['before']['seconds'], failed['guardian_prepare_seconds'])
        self.assertLess(record['after']['seconds'], failed['guardian_prepare_seconds'])
        self.assertLess(record['after']['recursive_visits'], record['before']['recursive_visits'])
        self.assertTrue(record['same_output_registration'])

    def test_alternate_native_source_can_be_addressed_by_its_git_id(self):
        capacities = load('capacities.json')
        source = capacities['fallback_source_restore']
        archive = (EVIDENCE / 'fallback-source.patch.gz').read_bytes()
        self.assertEqual(hashlib.sha256(gzip.decompress(archive)).hexdigest(),
                         source['patch_sha256'])
        commit = (EVIDENCE / 'fallback-commit.txt').read_bytes()
        obj = f'commit {len(commit)}'.encode() + bytes(1) + commit
        self.assertEqual(hashlib.sha1(obj).hexdigest(), capacities['native']['retained']['source'])
        self.assertEqual(commit.splitlines()[0].decode(), 'tree ' + source['tree'])
        self.assertEqual(commit.splitlines()[1].decode(), 'parent ' + source['base'])

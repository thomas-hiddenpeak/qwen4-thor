"""Check native ChatKit image-domain behavior against the captured browser wire."""
import copy
import gzip
import hashlib
import json
from pathlib import Path
import unittest

from tools.serve_recovery import ledger, profile_live_reuse as live


EVIDENCE = (Path(__file__).resolve().parents[2] /
            'docs/evidence/serve-chatkit-image-domains-20261208')


def read(name):
    return json.loads((EVIDENCE / name).read_bytes())


class ChatKitImageDomainQualification(unittest.TestCase):
    def test_profile_binds_the_browser_policy_and_the_observed_client(self):
        records = read('profile-observations.json')
        packages = read('packages.json')
        for program, track, record, parent in (
            ('primary', 'candidate', live.CHATKIT_IMAGE_DOMAINS_PRIMARY_RECORD,
             live.REALTIME_CREDENTIAL_PRIMARY_RECORD),
            ('fallback', 'retained', live.CHATKIT_IMAGE_DOMAINS_RETAINED_RECORD,
             live.REALTIME_CREDENTIAL_RETAINED_RECORD),
        ):
            receipt, witnesses, accepted, previous, _, _ = live.CHATKIT_IMAGE_DOMAINS_PREDECESSORS[record]
            self.assertEqual(parent, previous)
            self.assertEqual(accepted, records[track]['acceptance_sha256'])
            rows = records[track]['roles']
            self.assertEqual(set(rows), {'primary', 'light'})
            for capacity, row in rows.items():
                with self.subTest(program=program, capacity=capacity):
                    digest = ledger.digest(row)
                    self.assertEqual(digest, witnesses[capacity])
                    self.assertEqual(row['engine'], packages[program]['binary'])
                    current = dict(format=record, profile=capacity,
                                   identity=dict(binary_sha256=row['engine'], protocol_sha256=row['protocol']),
                                   environment=dict(lease_result_sha256=row['lease_sha256']),
                                   business=dict(live=dict(observation=row, acceptance_sha256=accepted,
                                                           evidence_sha256={receipt: digest})))
                    self.assertEqual(live.chatkit_image_domains_witness(current), row)
                    altered = copy.deepcopy(current)
                    altered['business']['live']['observation']['customer']['rotated'] = []
                    with self.assertRaises(ValueError):
                        live.chatkit_image_domains_witness(altered)

    def test_changed_empty_and_cleared_domains_survive_on_the_wire(self):
        for name in ('browser-wire.json.gz', 'fallback-wire.json.gz'):
            captures = json.loads(gzip.decompress((EVIDENCE / name).read_bytes()))
            for capacity, exchanges in captures.items():
                with self.subTest(file=name, capacity=capacity):
                    self.assertEqual(len(exchanges), 17)
                    lists = [json.loads(raw) for filename, raw in exchanges.items()
                             if filename.endswith('-threads.list.wire')]
                    self.assertEqual(lists[0]['data'][0]['allowed_image_domains'], ['static.example.test'])
                    events = [json.loads(line[6:]) for raw in exchanges.values()
                              for line in raw.splitlines() if line.startswith('data: ')]
                    updates = [event['thread'] for event in events if event['type'] == 'thread.updated']
                    self.assertEqual(len(updates), 2)
                    self.assertEqual(updates[0]['allowed_image_domains'],
                                     ['media.example.test', 'static.example.test'])
                    self.assertNotIn('allowed_image_domains', updates[1])
                    reads = [json.loads(raw) for filename, raw in exchanges.items()
                             if filename.endswith('-threads.get_by_id.wire')]
                    self.assertTrue(any(row.get('allowed_image_domains') == [] for row in reads))
                    self.assertTrue(any(row.get('error', {}).get('code') == 'object_not_found' for row in reads))

    def test_independent_fallback_and_normal_service_entrypoints(self):
        packages = read('packages.json')
        managed = read('managed-qualification.json')
        rollback = read('fallback.json')['source_restore']
        digest = hashlib.sha256((EVIDENCE / 'rollback-source.bundle').read_bytes()).hexdigest()
        self.assertEqual(digest, rollback['bundle_sha256'])
        self.assertEqual(rollback['restored'], packages['fallback']['native_source'])
        self.assertNotEqual(packages['primary']['binary'], packages['fallback']['binary'])
        self.assertEqual((managed['model_starts'], managed['client_requests'], managed['project_answers']), (2, 48, 4))
        for run in managed['packages']:
            with self.subTest(role=run['role']):
                self.assertEqual(run['package'], packages[run['role']]['manifest_sha256'])
                self.assertEqual(run['metrics']['continued'], {'revision': managed['physical_revision']})
                self.assertEqual(run['observed']['model_generation'], 1)

"""Tie package selection to actual SDK widget captures and their own capacity."""
import copy
import hashlib
import json
from pathlib import Path
import tarfile
import unittest

from tools.serve_recovery import ledger, profile_live_reuse as live


EVIDENCE = (Path(__file__).resolve().parents[2] /
            'docs/evidence/serve-chatkit-widget-serialization-20261209')


def read(name):
    return json.loads((EVIDENCE / name).read_bytes())


class ChatKitWidgetQualification(unittest.TestCase):
    def test_raw_owner_and_wire_belong_to_each_service(self):
        business = read('business.json')
        packages = read('packages.json')
        archive = EVIDENCE / business['wire_archive']['path']
        self.assertEqual(hashlib.sha256(archive.read_bytes()).hexdigest(),
                         business['wire_archive']['sha256'])
        with tarfile.open(archive, 'r:gz') as source:
            self.assertEqual(len(source.getnames()), 42)
            for label, observed in business['traces'].items():
                with self.subTest(label=label):
                    self.assertEqual(observed['engine'],
                                     packages[label.split('/')[0]]['binary'])
                    owner = source.extractfile(label + '/management.json').read()
                    self.assertEqual(hashlib.sha256(owner).hexdigest(),
                                     observed['management_sha256'])
                    rows = json.loads(owner)['data']
                    stored = next(row for row in rows
                                  if row['id'] == observed['stored_widget'])
                    widget = json.loads(stored['widget'])
                    self.assertIsNone(widget['record_meta']['unused'])
                    self.assertIsNone(widget['children'][0]['key'])
                    self.assertEqual(widget['children'][0]['value'],
                                     str(business['actual_query_revision']))
                    for filename, capture in observed['checked'].items():
                        body = source.extractfile(label + '/' + filename).read()
                        self.assertEqual(hashlib.sha256(body).hexdigest(),
                                         capture['sha256'])

    def test_widget_receipt_rejects_changed_capacity_and_public_fields(self):
        receipts = read('profile-observations.json')
        packages = read('packages.json')
        for role, track, fmt in (
                ('primary', 'candidate', live.CHATKIT_WIDGET_WIRE_PRIMARY_RECORD),
                ('fallback', 'retained', live.CHATKIT_WIDGET_WIRE_RETAINED_RECORD)):
            receipt, witnesses, approved, *_ = live.CHATKIT_WIDGET_WIRE_PREDECESSORS[fmt]
            self.assertEqual(receipts[track]['acceptance_sha256'], approved)
            for capacity, observation in receipts[track]['roles'].items():
                with self.subTest(role=role, capacity=capacity):
                    self.assertEqual(ledger.digest(observation), witnesses[capacity])
                    self.assertEqual(observation['engine'], packages[role]['binary'])
                    record = dict(format=fmt, profile=capacity,
                                  identity=dict(binary_sha256=observation['engine'],
                                                protocol_sha256=observation['protocol']),
                                  environment=dict(lease_result_sha256=observation['lease_sha256']),
                                  business=dict(live=dict(observation=observation,
                                                          evidence_sha256={receipt: witnesses[capacity]},
                                                          acceptance_sha256=approved)))
                    self.assertEqual(live.chatkit_widget_wire_witness(record), observation)
                    for field, value in (('notice_shapes', 0), ('raw_management_retained', False),
                                         ('arithmetic', '0'), ('peer_denied', 200), ('wire_digest', None)):
                        bad = copy.deepcopy(record)
                        bad['business']['live']['observation']['customer'][field] = value
                        with self.assertRaises(ValueError):
                            live.chatkit_widget_wire_witness(bad)
                    wrong = dict(record, profile='light' if capacity == 'primary' else 'primary')
                    with self.assertRaises(ValueError):
                        live.chatkit_widget_wire_witness(wrong)


if __name__ == '__main__':
    unittest.main()

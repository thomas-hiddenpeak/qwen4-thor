"""Replay the archived web image and verify the two qualified profile histories."""
import copy
import hashlib
import json
from pathlib import Path
import tarfile
import unittest

from tools.serve_recovery import ledger, profile_live_reuse as live


EVIDENCE = (Path(__file__).resolve().parents[2] /
            'docs/evidence/serve-web-search-image-results-20261209')


def read(name):
    return json.loads((EVIDENCE / name).read_bytes())


def read_archive(name, receipt):
    path = EVIDENCE / name
    if hashlib.sha256(path.read_bytes()).hexdigest() != receipt['sha256']:
        raise ValueError(f'Archive checksum mismatch for {name}')
    with tarfile.open(path, 'r:gz') as archive:
        members = {entry.name: archive.extractfile(entry).read() for entry in archive}
        if len(members) != len(archive.getmembers()):
            raise ValueError(f'Duplicate member in {name}')
    actual = {key: hashlib.sha256(body).hexdigest() for key, body in members.items()}
    if actual != receipt['members']:
        raise ValueError(f'Member checksum mismatch for {name}')
    return members


class WebImageResultsQualification(unittest.TestCase):
    def test_managed_history_matches_the_source_exchange(self):
        native = read('business.json')
        service = read('managed.json')
        sources = read_archive('native-http.tar.gz', native['original_http'])
        bodies = read_archive('managed-http.tar.gz', service['archive'])
        for role, run in service['roles'].items():
            with self.subTest(role=role):
                raw = sources[f'{role}/get-included.wire']
                self.assertEqual(hashlib.sha256(raw).hexdigest(), run['source_wire_sha256'])
                calls = [i for i in json.loads(raw)['output'] if i['type'] == 'web_search_call']
                self.assertEqual(len(calls), 1)
                public = json.loads(bodies[f'{role}/history-included.wire'])
                self.assertEqual(public, calls[0])
                self.assertEqual(public['results'], run['actual_image'])
                self.assertEqual(json.loads(bodies[f'{role}/import-search.wire'])['data'], [public])
                default = json.loads(bodies[f'{role}/history-default.wire'])['data']
                self.assertEqual(len(default), 1)
                self.assertEqual(default[0]['id'], public['id'])
                self.assertIsNone(default[0].get('results'))
                self.assertEqual(json.loads(bodies[f'{role}/history-peer.wire'])['error']['code'],
                                 'object_not_found')
                self.assertEqual(next(e['status'] for e in run['exchanges']
                                      if e['label'] == 'history-peer'), 404)

    def test_unconfigured_sources_keep_the_healthy_chat_available(self):
        for receipt, archive in (('default-business.json', 'default-http.tar.gz'),
                                 ('managed.json', 'managed-http.tar.gz')):
            doc = read(receipt)
            bodies = read_archive(archive, doc['archive'])
            for role, run in doc['roles'].items():
                with self.subTest(entry=receipt, role=role):
                    if 'web_deployment' in run:
                        self.assertFalse(run['web_deployment']['configured'])
                        self.assertIsNone(run['web_deployment']['sha256'])
                        self.assertFalse(run['web_deployment']['core_readiness_dependency'])
                    else:
                        self.assertEqual(run['model_generation'], 1)
                        self.assertTrue(run['cleanup']['owned_processes_gone'])
                        self.assertTrue(run['cleanup']['ports_free'])
                    codes = {e['label']: e['status'] for e in run['exchanges']}
                    self.assertEqual((codes['optional-search'], codes['healthy-chat']), (503, 200))
                    self.assertEqual(json.loads(bodies[f'{role}/optional-search.wire'])['error']['code'],
                                     'web_search_not_configured')
                    reply = json.loads(bodies[f'{role}/healthy-chat.wire'])
                    self.assertEqual(reply['choices'][0]['message']['content'].strip(), '42')

    def test_both_capacities_pin_the_image_and_the_owning_source(self):
        observations = read('profile-observations.json')
        packages = read('packages.json')['roles']
        native = read('business.json')['rows']
        extra = read('additional-capacities.json')['rows']
        for role, track, fmt in (('primary', 'candidate', live.WEB_IMAGE_RESULT_PRIMARY_RECORD),
                                 ('fallback', 'retained', live.WEB_IMAGE_RESULT_RETAINED_RECORD)):
            receipt, digests, approved, *_ = live.WEB_IMAGE_RESULT_PREDECESSORS[fmt]
            self.assertEqual(approved, packages[role]['accepted_inputs'])
            self.assertEqual(digests, observations[track]['witnesses'])
            self.assertEqual(len(packages[role]['client_files']), 13)
            self.assertEqual(packages[role]['licenses'], 38)
            for capacity, observed in observations[track]['roles'].items():
                with self.subTest(role=role, capacity=capacity):
                    captured = (native[role]['observed'] if native[role]['capacity'] == capacity
                                else extra[role])
                    selected = captured.get('image', captured.get('selected'))
                    self.assertEqual(observed['customer']['selected_image'], selected)
                    self.assertEqual(observed['customer']['wire_sha256'],
                                     ledger.digest(captured['exchanges']))
                    record = dict(format=fmt, profile=capacity,
                                  identity=dict(binary_sha256=observed['engine'],
                                                protocol_sha256=observed['protocol']),
                                  environment=dict(lease_result_sha256=observed['lease_sha256']),
                                  business=dict(live=dict(observation=observed,
                                                         evidence_sha256={receipt: digests[capacity]},
                                                         acceptance_sha256=approved)))
                    self.assertEqual(live.web_image_result_witness(record), observed)
                    for key, bad in (('selected_image', {}), ('default_image_hidden', False),
                                     ('foreign_status', 200), ('wire_sha256', None)):
                        other = copy.deepcopy(record)
                        other['business']['live']['observation']['customer'][key] = bad
                        with self.assertRaises(ValueError):
                            live.web_image_result_witness(other)


if __name__ == '__main__':
    unittest.main()

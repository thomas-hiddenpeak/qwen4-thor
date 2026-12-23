"""Require authenticated, attributable SDK responses and completed SIP transactions."""
from copy import deepcopy
import json
from pathlib import Path
import shutil
import tempfile
import unittest

from .issued_outbound_sdk import call_rows, campaign
from .render_sdk_matrix import sha
from .sdk_business_evidence import CLIENTS, EVIDENCE, Catalog


class OutboundRowsTest(unittest.TestCase):
    def setUp(self):
        self.directory = EVIDENCE / 'serve-live-outbound-sip-20261201'
        self.source = json.loads((self.directory / 'candidate-sdk-dial.json').read_bytes())
        self.catalog = Catalog([('POST', path) for path in (
            '/live/sessions', '/live/sessions/{session_id}/refer',
            '/live/sessions/{session_id}/hangup')])

    def test_candidate_wire_validates_the_collector(self):
        packets = call_rows(self.source['carrier'], self.source['requests'], CLIENTS, self.catalog)
        self.assertFalse(self.source['issued'])
        self.assertEqual(len(packets), 24)
        self.assertEqual(sum(200 <= row['status'] < 300 for _, row in packets), 18)

    def test_preserves_carrier_ownership_binary_response_and_sdk_identity(self):
        for fault in ('early', 'final_notify', 'wrong_session', 'trace', 'peer',
                      'accessor', 'different_target', 'body_on_hangup', 'missing_call'):
            with self.subTest(fault=fault):
                calls, rows = deepcopy(self.source['carrier']), deepcopy(self.source['requests'])
                if fault == 'early':
                    calls[0]['created_before_carrier_reply'] = False
                elif fault == 'final_notify':
                    calls[0]['notify'] = 202
                elif fault == 'wrong_session':
                    rows[2]['path'] = rows[6]['path']
                elif fault == 'trace':
                    rows[3]['trace'] = rows[1]['trace']
                elif fault == 'peer':
                    rows[1]['role'] = 'alpha'
                elif fault == 'accessor':
                    rows[0]['mode'] = 'resource' if rows[0]['mode'] == 'generic' else 'generic'
                elif fault == 'different_target':
                    rows[2]['request_sha256'] = 'a' * 64
                elif fault == 'body_on_hangup':
                    rows[3]['bytes'] = 1
                else:
                    calls.pop()
                with self.assertRaises(ValueError):
                    call_rows(calls, rows, CLIENTS, self.catalog)


class IssuedOutboundTest(unittest.TestCase):
    directory = EVIDENCE / 'serve-live-outbound-sip-20261201'

    def test_published_package_has_six_real_calls_and_eighteen_successes(self):
        name, rows, codes, source = campaign(self.directory, CLIENTS, Catalog.published())
        self.assertEqual(name, 'outbound-sip-call-control')
        self.assertEqual(source['revision'], 640)
        self.assertEqual(len(rows), 24)
        self.assertEqual(codes, {'200': 12, '201': 6, '404': 6})

    def test_binding_to_release_client_and_compute_monitor_survives_wire_rehash(self):
        leaves = ('issued-dial-sdk.json', 'issued-dial-wire.json', 'delivery.json', 'profiles.json', 'packages.json')
        for fault in ('wire', 'monitor', 'package', 'actor', 'provider', 'active'):
            with self.subTest(fault=fault), tempfile.TemporaryDirectory() as tmp:
                directory = Path(tmp)/self.directory.name
                directory.mkdir()
                for leaf in leaves:
                    shutil.copyfile(self.directory/leaf, directory/leaf)
                shutil.copytree(self.directory/'actors', directory/'actors')
                receipt = directory/'issued-dial-sdk.json'
                proof = json.loads(receipt.read_bytes())
                if fault == 'wire':
                    wire = directory/'issued-dial-wire.json'
                    data = json.loads(wire.read_bytes())
                    data['calls'][0]['bye_final'] = 487
                    wire.write_text(json.dumps(data))
                    proof['verification']['wire_sha256'] = sha(wire)
                elif fault == 'monitor':
                    proof['verification']['model_context_observed'] = False
                elif fault == 'package':
                    proof['engine'] = 'f' * 64
                elif fault == 'actor':
                    (directory/'actors'/'dial-sdk-reader.py').write_text('changed')
                elif fault == 'provider':
                    proof['verification']['egress'] = True
                else:
                    release = directory/'delivery.json'
                    data = json.loads(release.read_bytes())
                    data['publication']['desired'] = 'SERVING'
                    release.write_text(json.dumps(data))
                    proof['delivery_sha256'] = sha(release)
                receipt.write_text(json.dumps(proof))
                with self.assertRaises(ValueError):
                    campaign(directory, CLIENTS, Catalog.published())


if __name__ == '__main__':
    unittest.main()

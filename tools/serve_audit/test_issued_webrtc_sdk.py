"""Keep successful Realtime calls tied to their SDK, session, wire contract and release."""
from copy import deepcopy
import json
import unittest

from .issued_webrtc_sdk import call_rows, campaign
from .sdk_business_evidence import Catalog, CLIENTS, EVIDENCE


class RealtimeCallControlsTest(unittest.TestCase):
    directory = EVIDENCE / 'serve-realtime-call-controls-sdk-20261201'

    @classmethod
    def setUpClass(cls):
        cls.wire = json.loads((cls.directory / 'wire.json').read_bytes())
        cls.catalog = Catalog.published()

    def test_six_issued_calls_preserve_positive_and_negative_controls(self):
        name, rows, statuses, source = campaign(self.directory, CLIENTS, self.catalog)
        self.assertEqual(name, 'realtime-webrtc-call-controls')
        self.assertEqual(source['revision'], 640)
        self.assertEqual(len(rows), 24)
        self.assertEqual(statuses, {'201': 6, '200': 6, '404': 12})
        self.assertEqual({sdk for sdk, row in rows if row['status'] == 201}, set(CLIENTS))

    def test_call_identity_ownership_transport_and_business_response(self):
        for field in ('duplicate_call', 'duplicate_session', 'unbound_location', 'foreign_owner',
                      'repeat_trace', 'foreign_route', 'wrong_sdk', 'body_on_hangup',
                      'protected_update', 'business_reply', 'warm_ice', 'unavailable_stream'):
            with self.subTest(field=field):
                calls, rows = deepcopy(self.wire['calls']), deepcopy(self.wire['rows'])
                if field == 'duplicate_call':
                    calls[0]['id'] = calls[1]['id']
                elif field == 'duplicate_session':
                    calls[0]['session'] = calls[1]['session']
                elif field == 'unbound_location':
                    rows[0]['location'] = rows[4]['location']
                elif field == 'foreign_owner':
                    rows[1]['role'] = 'alpha'
                elif field == 'repeat_trace':
                    rows[3]['trace'] = rows[2]['trace']
                elif field == 'foreign_route':
                    rows[2]['path'] = rows[6]['path']
                elif field == 'wrong_sdk':
                    rows[0]['version'] = '0.0.0'
                elif field == 'body_on_hangup':
                    rows[2]['bytes'] = 1
                elif field == 'protected_update':
                    calls[0]['protected_update'] = False
                elif field == 'business_reply':
                    next(c for c in calls if c['application_reply'] is not None)['application_reply'] = '0'
                elif field == 'warm_ice':
                    calls[0]['ice_loopback_candidates'] = 0
                else:
                    calls[0]['data_events'] = 0
                with self.assertRaises(ValueError):
                    call_rows(calls, rows, CLIENTS, self.catalog)

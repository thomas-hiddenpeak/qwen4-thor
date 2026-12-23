"""Reject incomplete carriers, substituted forks and misattributed SDK successes."""
from copy import deepcopy
import json
import unittest

from .issued_incoming_sdk import campaign, rows_for_sessions
from .sdk_business_evidence import Catalog, CLIENTS, EVIDENCE


class IncomingCallTest(unittest.TestCase):
    directory = EVIDENCE / 'serve-live-incoming-fork-sdk-20261201'

    @classmethod
    def setUpClass(cls):
        cls.source = json.loads((cls.directory/'issued.json').read_bytes())['receipts']['record_id']
        cls.wire = json.loads((cls.directory/'wire.json').read_bytes())
        cls.catalog = Catalog.published()

    def test_recorded_and_incoming_business(self):
        _, packets, statuses, _ = campaign(self.directory, CLIENTS, self.catalog)
        self.assertEqual(len(packets), 48)
        self.assertEqual(statuses, {'404': 24, '200': 18, '201': 6})

    def test_incomplete_exchange_is_rejected(self):
        edits = [
            ('forks', 0, 'child', self.source),
            ('forks', 0, 'child', self.wire['forks'][1]['child']),
            ('forks', 2, 'permission', 'ok'),
            ('forks', 0, 'owner', self.wire['forks'][1]['owner']),
            ('incoming', 0, 'invite', [180, 200]),
            ('incoming', 0, 'transaction', self.wire['incoming'][1]['transaction']),
            ('incoming', 1, 'transfer', [202]),
            ('incoming', 3, 'notifications', self.wire['incoming'][2]['notifications']),
            ('rows', 0, 'role', 'alpha'),
            ('rows', 1, 'request_sha256', '1'*64),
            ('rows', 4, 'trace', self.wire['rows'][0]['trace']),
            ('rows', 1, 'mode', 'resource'),
            ('rows', -1, 'status', 429),
            ('rows', -1, 'path', self.wire['rows'][0]['path']),
        ]
        for field, i, name, bad in edits:
            with self.subTest(field=field,index=i,name=name):
                wire = deepcopy(self.wire)
                wire[field][i][name] = bad
                with self.assertRaises(ValueError):
                    rows_for_sessions(wire, self.source, CLIENTS, self.catalog)

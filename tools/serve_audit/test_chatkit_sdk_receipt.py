"""Mutation checks on a credential-redacted transcript from the CPU SDK fixture."""
import json
from pathlib import Path
import unittest

from .chatkit_sdk_receipt import verify_actor
from .sdk_business_evidence import Catalog


class ChatKitReceiptTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.catalog = Catalog.published()

    def setUp(self):
        root = Path(__file__).resolve().parents[2] / 'docs/evidence/serve-chatkit-sdk-20261129'
        self.record = json.loads((root/'cpu-example.json').read_bytes())
        self.rows = self.record['requests']

    def verify(self):
        return verify_actor(self.record, 'python-3.55.1', 476, self.catalog)

    def test_valid_transcript(self):
        self.assertEqual(len(self.verify()), 10)

    def test_pagination_cursor(self):
        self.rows[4]['query'] = self.rows[3]['query']
        with self.assertRaisesRegex(ValueError, 'cursor request'):
            self.verify()

    def test_wrong_tool_output(self):
        self.rows[3]['reply']['data'][1]['output'] = '{"publication_revision":99}'
        with self.assertRaisesRegex(ValueError, 'business readback'):
            self.verify()

    def test_private_credential_retained(self):
        self.rows[0]['reply']['client_secret'] = 'example'
        with self.assertRaisesRegex(ValueError, 'redaction'):
            self.verify()

    def test_revoke_wrong_grant(self):
        self.rows[7]['client_secret_sha256'] = '0' * 64
        with self.assertRaisesRegex(ValueError, 'another grant'):
            self.verify()

    def test_missing_auth_boundary(self):
        self.record['browser'][3]['status'] = 200
        with self.assertRaisesRegex(ValueError, 'revocation'):
            self.verify()

    def test_response_trace_reused(self):
        self.rows[6]['trace'] = self.rows[5]['trace']
        with self.assertRaisesRegex(ValueError, 'trace'):
            self.verify()

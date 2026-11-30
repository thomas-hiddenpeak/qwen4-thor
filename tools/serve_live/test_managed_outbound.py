"""Check durable call metadata against the deployment's recording consent."""
import tempfile
import unittest
from pathlib import Path

from tools.serve_live.managed_outbound import stored_metadata
from tools.serve_service.package import sha


class RecordingMetadata(unittest.TestCase):
    def test_disabled_zero_enabled_exact_one_and_prior_bytes(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            session = 'live_'+'a'*32
            self.assertIsNone(stored_metadata(root,session,False))
            with self.assertRaisesRegex(RuntimeError, 'permission'):
                stored_metadata(root,session,True)
            first = root/('client.live_recording.'+session+'.json')
            first.write_bytes(b'recorded')
            self.assertEqual(stored_metadata(root,session,True),sha(first))
            with self.assertRaisesRegex(RuntimeError, 'permission'):
                stored_metadata(root,session,False)
            (root/('other.live_recording.'+session+'.json')).write_bytes(first.read_bytes())
            with self.assertRaisesRegex(RuntimeError, 'permission'):
                stored_metadata(root,session,True)

    def test_recording_lookup_requires_one_exact_session_id(self):
        with tempfile.TemporaryDirectory() as temp, self.assertRaisesRegex(RuntimeError, 'identity'):
            stored_metadata(Path(temp),'live_*',False)

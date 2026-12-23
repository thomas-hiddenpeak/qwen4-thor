"""Check durable call metadata against the deployment's recording consent."""
import hashlib
import json
import tempfile
import unittest
from pathlib import Path

from tools.serve_live.managed_outbound import stored_metadata, verify_metadata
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

    def test_one_authorized_download_advances_only_the_captured_revision(self):
        def encode(value):
            return json.dumps(value, separators=(',', ':')).encode()

        def wrap(record):
            return encode(dict(record=record, sha256=hashlib.sha256(encode(record)).hexdigest()))

        with tempfile.TemporaryDirectory() as temp:
            out = Path(temp)
            objects = out/'state/application-objects'
            objects.mkdir(parents=True)
            session = 'live_'+'a'*32
            path = objects/('owner.live_recording.'+session+'.json')
            snapshot = out/'prepare-recording-metadata.json'
            original = dict(kind='live_recording', id=session, owner='owner', revision=2,
                            created_at=100, expires_at=200, data={'frames':10})
            path.write_bytes(wrap(original))
            digest = stored_metadata(objects, session, True, snapshot=snapshot)
            self.assertEqual(snapshot.read_bytes(), path.read_bytes())
            with self.assertRaises(FileExistsError):
                stored_metadata(objects, session, True, snapshot=snapshot)
            def check(after=True):
                verify_metadata(out, 'prepare', session, True, digest, after)
            check(False)
            advanced = dict(original, revision=3)
            path.write_bytes(wrap(advanced))
            check()
            for change in [dict(revision=2), dict(revision=4), dict(owner='other'),
                           dict(data={'frames':9}), dict(expires_at=201), dict(created_at=99),
                           dict(id='live_'+'b'*32)]:
                with self.subTest(change=change), self.assertRaises(RuntimeError):
                    path.write_bytes(wrap(dict(advanced, **change)))
                    check()
            path.write_bytes(wrap(advanced))
            with self.assertRaises(RuntimeError):
                check(False)
            broken = json.loads(snapshot.read_bytes())
            broken['sha256'] = '0'*64
            snapshot.write_bytes(encode(broken))
            with self.assertRaises(RuntimeError):
                check()
            with self.assertRaisesRegex(RuntimeError, 'Invalid captured'):
                verify_metadata(out, 'prepare', session, True, sha(snapshot), True)

    def test_recording_lookup_requires_one_exact_session_id(self):
        with tempfile.TemporaryDirectory() as temp, self.assertRaisesRegex(RuntimeError, 'identity'):
            stored_metadata(Path(temp),'live_*',False)

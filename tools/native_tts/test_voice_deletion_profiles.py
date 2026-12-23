"""Targeted controls against the recorded candidate HTTPS responses."""
import copy
import os
import stat
import tempfile
from pathlib import Path
import unittest

from tools.native_tts import voice_deletion_profiles as voice
from tools.serve_service import package


class DeletionProfiles(unittest.TestCase):
    def setUp(self):
        rows = [r for r in package.read(voice.DIRECTORY/'requests.json') if r['sdk'] == 'python-3.42.1']
        self.pair = [rows[0]['reply']['id'], rows[3]['reply']['id']]
        self.rows = [dict(client='beta' if i==1 else 'alpha', method=r['method'], path=r['path'],
                          status=r['status'], body=r['reply']) for i,r in enumerate(rows)]

    def test_persisted_pairs_have_separate_scoped_records_and_private_blobs(self):
        pairs, files = voice.fixture()
        self.assertEqual(len(set(pairs['primary'] + pairs['light'])), 4)
        self.assertEqual(len(files), 8)
        self.assertTrue(all(Path(p).is_file() for p in files))

    def test_installed_format_and_records_are_private_even_with_shared_umask(self):
        with tempfile.TemporaryDirectory(dir=os.environ['Q4T_TEST_OUTPUT_DIR']) as tmp:
            store = Path(tmp)/'store'
            old = os.umask(0o002)
            try:
                voice.install_store(store, voice.fixture()[1])
            finally:
                os.umask(old)
            self.assertEqual(stat.S_IMODE(store.stat().st_mode), 0o700)
            self.assertEqual(len(list(store.iterdir())), 9)
            for path in store.iterdir():
                self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600, path.name)
            with self.assertRaises(FileExistsError):
                voice.install_store(store, voice.fixture()[1])

    def test_success_read_and_rejections_match_the_original_wire_rows(self):
        voice.check(self.rows, self.pair)

    def test_each_changed_observation_fails(self):
        changes = [
            lambda r:r.pop(),
            lambda r:r[0]['body'].update(id='wrong'),
            lambda r:r[1].update(client='alpha'),
            lambda r:r[2]['body'].update(object='audio.voice.deleted'),
            lambda r:r[3]['body'].update(object='audio.voice'),
            lambda r:r[3]['body'].update(id=self.pair[0]),
            lambda r:r[3]['body'].update(deleted=1),
            lambda r:r[4].update(status=200),
            lambda r:r[5]['body'].update(id=self.pair[0]),
            lambda r:r[5]['body']['error'].update(code=''),
        ]
        for i, change in enumerate(changes):
            with self.subTest(i=i):
                rows = copy.deepcopy(self.rows)
                change(rows)
                with self.assertRaises((ValueError, RuntimeError)):
                    voice.check(rows, self.pair)

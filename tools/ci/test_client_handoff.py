from hashlib import sha256
import io
import json
from pathlib import Path
import subprocess
import tarfile
import tempfile
import unittest
from unittest.mock import patch

from tools.ci import client_handoff as handoff


class ClientHandoffTests(unittest.TestCase):
    def git(self, *args):
        return subprocess.check_output(
            ['git', '-c', 'user.name=Fixture', '-c', 'user.email=test@example.invalid',
             '-c', 'core.hooksPath=/dev/null', '-c', 'commit.gpgSign=false', *args], cwd=self.root)

    def commit(self):
        self.git('add', 'docs', *handoff.FILES)
        self.git('commit', '-qm', 'fixture')
        return self.git('rev-parse', 'HEAD').decode().strip()

    def write(self, path, value):
        target = self.root / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(value))
        return sha256(target.read_bytes()).hexdigest()

    def setUp(self):
        build = handoff.ROOT / 'build'
        build.mkdir(exist_ok=True)
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory(dir=build))).resolve()
        self.git('init', '-q', '--object-format=sha1')
        entries = {f: self.write(f, f) for f in handoff.FILES}
        self.stage = 'docs/evidence/test-client/'
        guide = self.stage + 'README.md'
        readback = self.stage + 'readback.json'
        self.write(guide, 'guide')
        self.data = handoff.archive(handoff.Snapshot(self.root), self.commit())
        self.digest = sha256(self.data).hexdigest()
        self.receipt = dict(inputs=entries, artifacts={
            guide: sha256((self.root / guide).read_bytes()).hexdigest(),
            readback: self.write(readback, dict(files=entries, final_archive_sha256=self.digest)),
        })
        self.write(self.stage + 'change-validation.json', self.receipt)
        self.row = dict(reader_delivery=guide.removeprefix('docs/'), package=handoff.PACKAGE,
                        state='source_and_standalone_verified', sha256=self.digest)
        self.write(handoff.GOALS, dict(execution_queue=dict(chat_responses_client_handoff=self.row)))
        self.source = self.commit()
        self.target = self.root / 'build' / 'clients' / self.digest / handoff.PACKAGE

    def test_reproduce_from_commit_and_reuse_without_overwriting(self):
        (self.root / handoff.FILES[1]).write_text('uncommitted')
        result = handoff.run(self.root)
        self.assertEqual(result, dict(commit=self.source, archive=str(self.target),
                                      sha256=self.digest, files=8))
        inode = self.target.stat().st_ino
        self.assertEqual(self.target.read_bytes(), self.data)
        self.assertEqual(handoff.run(self.root), result)
        self.assertEqual(self.target.stat().st_ino, inode)

    def test_verify_is_read_only_and_never_builds(self):
        candidate = self.root / 'received'
        candidate.write_bytes(self.data)
        with patch.object(handoff, 'archive', side_effect=AssertionError):
            self.assertEqual(handoff.run(self.root, check=candidate)['sha256'], self.digest)
            candidate.write_bytes(self.data + b'added')
            with self.assertRaisesRegex(ValueError, 'SHA-256'):
                handoff.run(self.root, check=candidate)
        self.assertFalse(self.target.parent.exists())

    def test_stale_source_and_exact_prior_commit(self):
        self.write(handoff.FILES[1], 'new content')
        self.commit()
        with self.assertRaisesRegex(ValueError, 'sources'):
            handoff.run(self.root)
        self.assertFalse(self.target.exists())
        with self.assertRaisesRegex(ValueError, 'exact'):
            handoff.run(self.root, self.source[:8])
        self.assertEqual(handoff.run(self.root, self.source)['commit'], self.source)

    def test_wrong_handoff_identity(self):
        self.row['sha256'] = '0' * 64
        self.write(handoff.GOALS, dict(execution_queue=dict(chat_responses_client_handoff=self.row)))
        self.commit()
        with self.assertRaisesRegex(ValueError, 'identity'):
            handoff.run(self.root)

    def test_guide_and_source_pins(self):
        self.receipt['inputs']['LICENSE'] = '1' * 64
        self.write(self.stage + 'change-validation.json', self.receipt)
        self.commit()
        with self.assertRaisesRegex(ValueError, 'sources'):
            handoff.run(self.root)
        self.write(self.stage + 'README.md', 'replaced')
        self.commit()
        with self.assertRaisesRegex(ValueError, 'proof'):
            handoff.run(self.root)

    def test_existing_copy_is_never_replaced(self):
        self.target.parent.mkdir(parents=True)
        self.target.write_bytes(b'keep')
        with self.assertRaisesRegex(ValueError, 'replace'):
            handoff.run(self.root)
        self.assertEqual(self.target.read_bytes(), b'keep')
        self.assertEqual(list(self.target.parent.iterdir()), [self.target])

    def test_redirected_directory_is_not_used(self):
        outside = self.root / 'other'
        outside.mkdir()
        (self.root / 'build').symlink_to(outside)
        with self.assertRaisesRegex(ValueError, 'redirected'):
            handoff.run(self.root)
        self.assertEqual(list(outside.iterdir()), [])

    def test_member_contract_even_for_matching_archive_digest(self):
        for names, reason in (([], 'Incomplete'), (['LICENSE'] * 2, 'Unexpected'),
                              (['../extra'], 'Unexpected'), (['LICENSE'], 'differs')):
            with self.subTest(reason=reason):
                data = io.BytesIO()
                with tarfile.open(fileobj=data, mode='w:gz') as tar:
                    for name in names:
                        tar.addfile(tarfile.TarInfo(name))
                data.seek(0)
                expected = 'f' * 64 if reason == 'differs' else sha256(b'').hexdigest()
                with self.assertRaisesRegex(ValueError, reason):
                    handoff.verify_archive(data, sha256(data.getvalue()).hexdigest(),
                                           {'LICENSE': expected})


if __name__ == '__main__':
    unittest.main()

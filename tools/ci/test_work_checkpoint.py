"""Exercise actual Git changes and uncertain external effects without running them."""
import json
from pathlib import Path
import subprocess
import tempfile
import unittest

from tools.ci import work_checkpoint as checkpoint


class WorkCheckpointTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.git('init', '-q')
        self.git('config', 'user.email', 'fixture@example.invalid')
        self.git('config', 'user.name', 'Fixture')
        (self.root / '.gitignore').write_text('.q4t-work/\n')
        self.git('add', '.gitignore')
        self.git('commit', '-qm', 'initial')
        self.git('branch', 'baseline')

    def git(self, *args):
        return subprocess.check_output(['git', *args], cwd=self.root).strip()

    def save(self, **kwargs):
        return checkpoint.save(self.root, 'stage.1', 'contracts passed', 'compare pair',
                               base='baseline', **kwargs)

    def inspect(self):
        return checkpoint.review(self.root, 'stage.1')

    def test_clean_work_can_be_inspected_twice_without_writes(self):
        path = self.save()
        before = path.read_bytes()
        self.assertEqual(self.inspect()['result'], 'unchanged')
        self.assertEqual(self.inspect()['changes'], [])
        self.assertEqual(path.read_bytes(), before)
        self.assertEqual(path.stat().st_mode & 0o077, 0)
        self.assertFalse(self.git('status', '--porcelain'))

    def test_pending_effect_is_never_replayed(self):
        marker = self.root / 'injected'
        self.save(pending=['check remote before retry', 'touch ' + str(marker)])
        report = self.inspect()
        self.assertEqual(report['result'], 'review')
        self.assertEqual(report['changes'], ['pending'])
        self.assertFalse(marker.exists())
        with self.assertRaises(FileExistsError):
            self.save()
        self.assertEqual(self.inspect(), report)

    def test_pause_takes_precedence_over_drift(self):
        self.save(paused=True, pending=['publish unknown'])
        self.git('checkout', '-qb', 'other')
        result = self.inspect()
        self.assertEqual(result['result'], 'paused')
        self.assertIn('branch', result['changes'])

    def test_head_and_reference_advance_independently(self):
        self.save()
        self.git('commit', '--allow-empty', '-qm', 'other')
        self.assertEqual(self.inspect()['changes'], ['head'])
        self.git('branch', '-f', 'baseline', 'HEAD')
        self.assertEqual(self.inspect()['changes'], ['head', 'base_commit'])

    def test_uncommitted_at_either_end_requires_review(self):
        self.save()
        file = self.root / 'draft'
        file.write_text('local')
        self.assertIn('uncommitted', self.inspect()['changes'])
        checkpoint.save(self.root, 'dirty', 'partial', 'reconcile')
        file.unlink()
        self.assertIn('uncommitted', checkpoint.review(self.root, 'dirty')['changes'])

    def test_unsafe_names_and_links_rejected(self):
        for name in ('..', '', '/bad', 'sub/dir', '.local'):
            with self.assertRaises(ValueError):
                checkpoint.save(self.root, name, 'partial', 'compare')
        self.assertFalse((self.root / '.q4t-work').exists())
        (self.root / '.q4t-work').symlink_to(self.root)
        with self.assertRaises(ValueError):
            self.save()

    def test_review_rejects_corrupt_state_without_repair(self):
        with self.assertRaises(ValueError):
            self.inspect()
        self.assertFalse((self.root / '.q4t-work').exists())
        path = self.save()
        data = json.loads(path.read_bytes())
        path.write_text(json.dumps(dict(data, paused='false')))
        with self.assertRaises(ValueError):
            self.inspect()
        path.unlink()
        path.symlink_to(self.root / '.gitignore')
        with self.assertRaises(ValueError):
            self.inspect()

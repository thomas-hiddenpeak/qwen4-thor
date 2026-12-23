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

    def test_actual_files_are_read_only_and_cover_only_the_selected_delivery(self):
        self.qualify_title()
        commit = self.git('rev-parse', 'HEAD').decode().strip()
        self.write('notes', 'not shipped')
        with (patch.object(handoff, 'archive', side_effect=AssertionError),
              patch.object(handoff, 'publish', side_effect=AssertionError)):
            for options, row, count in (({}, self.row, 8), ({'tool_followup': True}, self.followup, 10),
                                        ({'project_title': True}, self.title, 16)):
                self.assertEqual(handoff.run(self.root, check_files=self.root, **options),
                                 dict(commit=commit, directory=str(self.root), files=count,
                                      source_commit=row.get('source_commit', commit), package=row['package'],
                                      archives_checked=False, expected_archive_sha256=row['sha256']))
        self.assertFalse(self.target.parent.exists())
        # The worktree has changed but Git still reports a matching tree.
        self.write('tools/serve_responses/write_client.py', 'another version')
        self.assertEqual(handoff.run(self.root, check_files=self.root)['files'], 8)
        for options in ({'tool_followup': True}, {'project_title': True}):
            with self.assertRaisesRegex(ValueError, 'write_client.py'):
                handoff.run(self.root, check_files=self.root, **options)
        self.assertEqual((self.root / 'notes').read_text(), '"not shipped"')

    def test_files_reject_wrong_mode_missing_and_redirected_members(self):
        link = self.root / 'root-link'
        link.symlink_to(self.root, target_is_directory=True)
        with self.assertRaises(OSError):
            handoff.run(self.root, check_files=str(link) + '/')
        member = self.root / handoff.FILES[-1]
        member.chmod(0o755)
        with self.assertRaisesRegex(ValueError, 'regular'):
            handoff.run(self.root, check_files=self.root)
        member.chmod(0o644)
        copy = member.rename(self.root / 'copy')
        with self.assertRaises(FileNotFoundError):
            handoff.run(self.root, check_files=self.root)
        member.mkdir()
        with self.assertRaisesRegex(ValueError, 'regular'):
            handoff.run(self.root, check_files=self.root)
        member.rmdir()
        member.symlink_to(copy)
        with self.assertRaisesRegex(ValueError, 'regular'):
            handoff.run(self.root, check_files=self.root)
        member.unlink()
        copy.rename(member)
        saved = member.parent.rename(self.root / 'saved')
        member.parent.symlink_to(saved, target_is_directory=True)
        with self.assertRaises(OSError):
            handoff.run(self.root, check_files=self.root)
        with self.assertRaisesRegex(ValueError, 'either'):
            handoff.run(self.root, check=self.target, check_files=self.root)

    def test_files_use_the_recording_commit_even_when_shallow_or_changed(self):
        self.qualify_title()
        recorded = self.git('rev-parse', 'HEAD').decode().strip()
        shallow = self.root / 'shallow'
        self.git('clone', '--quiet', '--no-local', '--depth=1', str(self.root), str(shallow))
        with patch.object(handoff, 'archive', side_effect=AssertionError):
            result = handoff.run(shallow, check_files=shallow, project_title=True)
            self.assertEqual(result['source_commit'], self.title['source_commit'])
        self.assertNotEqual(recorded, self.title['source_commit'])
        with self.assertRaisesRegex(ValueError, 'No standalone'):
            handoff.run(self.root, self.title['source_commit'], check_files=shallow, project_title=True)
        # The new checkout has newer source than its independently pinned package.
        self.write('tools/serve_responses/stream_client.py', 'newer')
        self.commit()
        with self.assertRaisesRegex(ValueError, 'stream_client.py'):
            handoff.run(self.root, check_files=self.root, project_title=True)
        self.assertEqual(handoff.run(self.root, recorded, check_files=shallow, project_title=True), result)
        with self.assertRaisesRegex(ValueError, 'exact'):
            handoff.run(self.root, recorded[:8], check_files=shallow, project_title=True)

    def test_file_actions_are_exclusive(self):
        with (patch.object(handoff, 'ROOT', self.root), patch('sys.stdout', new_callable=io.StringIO) as out,
              patch('sys.argv', ['client_handoff', '--check-files', str(self.root)])):
            handoff.main()
            self.assertFalse(json.loads(out.getvalue())['archives_checked'])
        with (patch.object(handoff, 'ROOT', self.root), patch('sys.stderr', new_callable=io.StringIO),
              patch('sys.argv', ['client_handoff', '--check-files', '']), self.assertRaises(SystemExit) as failure):
            handoff.main()
        self.assertEqual(failure.exception.code, 2)
        for option in (['--build'], ['--check', str(self.target)]):
            with (patch('sys.argv', ['client_handoff', '--check-files', str(self.root), *option]),
                  patch('sys.stderr', new_callable=io.StringIO), self.assertRaises(SystemExit) as failure):
                handoff.main()
            self.assertEqual(failure.exception.code, 2)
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

    def qualify_followup(self):
        # Include the declaration and both runtimes from one source snapshot.
        files = {name: self.write(name, name) for name in handoff.FOLLOWUP_FILES}
        self.git('add', *handoff.FOLLOWUP_FILES)
        pinned = self.commit()
        data = handoff.archive(handoff.Snapshot(self.root), pinned, handoff.FOLLOWUP_FILES)
        stage = 'docs/evidence/test-followup/'
        guide, readback = stage + 'README.md', stage + 'readback.json'
        digest = sha256(data).hexdigest()
        self.followup = dict(self.row, source_commit=pinned, sha256=digest, package=handoff.FOLLOWUP_PACKAGE,
                             reader_delivery=guide.removeprefix('docs/'))
        self.proof = dict(source_commit=pinned, files=files, final_archive_sha256=digest)
        self.write(stage + 'change-validation.json', dict(inputs=files, artifacts={
            guide: self.write(guide, 'follow-up'), readback: self.write(readback, self.proof)}))
        self.queue = dict(chat_responses_client_handoff=self.row, tool_followup_client_handoff=self.followup)
        self.write(handoff.GOALS, dict(execution_queue=self.queue))
        self.commit()
        return data

    def qualify_title(self):
        self.qualify_followup()
        names = handoff.PROJECT_TITLE_FILES
        files = {name: self.write(name, name) for name in names}
        self.git('add', *names)
        source = self.commit()
        data = handoff.archive(handoff.Snapshot(self.root), source, names)
        stage = 'docs/evidence/test-title/'
        guide, readback = stage + 'README.md', stage + 'readback.json'
        digest = sha256(data).hexdigest()
        self.title = dict(self.row, source_commit=source, sha256=digest, package=handoff.PROJECT_TITLE_PACKAGE,
                          reader_delivery=guide.removeprefix('docs/'))
        proof = dict(source_commit=source, files=files, final_archive_sha256=digest)
        self.write(stage + 'change-validation.json', dict(inputs=files, artifacts={
            guide: self.write(guide, 'title'), readback: self.write(readback, proof)}))
        self.queue['project_title_client_handoff'] = self.title
        self.write(handoff.GOALS, dict(execution_queue=self.queue))
        self.commit()
        return data

    def test_title_package_is_independent_and_pinned_after_changes(self):
        with self.assertRaisesRegex(ValueError, 'No standalone'):
            handoff.run(self.root, project_title=True)
        with self.assertRaisesRegex(ValueError, 'Choose one'):
            handoff.run(self.root, project_title=True, tool_followup=True)
        data = self.qualify_title()
        result = handoff.run(self.root, project_title=True)
        path = Path(result['archive'])
        self.assertEqual(result['files'], 16)
        self.assertEqual(path.name, handoff.PROJECT_TITLE_PACKAGE)
        self.assertEqual(path.read_bytes(), data)
        self.assertEqual(result, handoff.run(self.root, project_title=True, check=path))
        self.assertEqual(handoff.run(self.root)['sha256'], self.digest)
        self.assertEqual(handoff.run(self.root, tool_followup=True)['sha256'], self.followup['sha256'])
        self.assertEqual(set(handoff.PROJECT_TITLE_FILES) - set(handoff.FILES) - set(handoff.FOLLOWUP_FILES),
                         {'tools/examples/response_project_title.py', 'tools/examples/js/response_project_title.mjs'})
        shallow = self.root / 'shallow'
        self.git('clone', '--quiet', '--no-local', '--depth=1', str(self.root), str(shallow))
        self.assertEqual(Path(handoff.run(shallow, project_title=True)['archive']).read_bytes(), data)
        self.write('tools/examples/response_project_title.py', 'new title reader')
        self.git('add', 'tools/examples/response_project_title.py')
        later = self.commit()
        repo = handoff.Snapshot(self.root)
        self.assertFalse(handoff.pinned_delivery(repo, later, self.queue, handoff.PROJECT_TITLE)['matches_tree'])
        self.assertTrue(handoff.followup_delivery(repo, later, self.queue)['matches_tree'])
        path.unlink()
        self.assertEqual(handoff.run(self.root, project_title=True)['source_commit'], self.title['source_commit'])
        self.assertEqual(path.read_bytes(), data)

    def test_title_package_refuses_mixing_and_overwrite(self):
        data = self.qualify_title()
        path = Path(handoff.run(self.root, project_title=True)['archive'])
        followup = Path(handoff.run(self.root, tool_followup=True)['archive'])
        for wrong in (self.data, followup.read_bytes(), data[:-1], data + b'x'):
            path.write_bytes(wrong)
            for check in (None, path):
                with self.assertRaises(ValueError):
                    handoff.run(self.root, project_title=True, check=check)
                self.assertEqual(path.read_bytes(), wrong)
        self.title['source_commit'] = self.source
        self.write(handoff.GOALS, dict(execution_queue=self.queue))
        self.commit()
        with self.assertRaisesRegex(ValueError, 'source commit'):
            handoff.run(self.root, project_title=True, check=followup)

    def test_followup_package_is_separate_and_reproducible_after_source_changes(self):
        with self.assertRaisesRegex(ValueError, 'No standalone'):
            handoff.run(self.root, tool_followup=True)
        data = self.qualify_followup()
        result = handoff.run(self.root, tool_followup=True)
        self.assertEqual(result['source_commit'], self.proof['source_commit'])
        self.assertEqual(result['files'], 10)
        self.assertEqual(handoff.run(self.root)['sha256'], self.digest)
        target = Path(result['archive'])
        self.assertEqual(target.name, handoff.FOLLOWUP_PACKAGE)
        self.assertEqual(target.read_bytes(), data)
        changed = 'tools/serve_responses/write_client.py'
        self.write(changed, 'new writer')
        self.git('add', changed)
        later = self.commit()
        target.unlink()
        result = handoff.run(self.root, tool_followup=True)
        self.assertEqual(result['commit'], later)
        self.assertEqual(target.read_bytes(), data)
        self.assertFalse(handoff.followup_delivery(
            handoff.Snapshot(self.root), later, self.queue)['matches_tree'])

    def test_followup_rebuild_uses_pinned_modes_even_when_file_bytes_match(self):
        data = self.qualify_followup()
        changed = 'tools/serve_responses/write_client.py'
        self.git('update-index', '--chmod=+x', changed)
        later = self.commit()
        repo = handoff.Snapshot(self.root)
        self.assertEqual(repo.hashes(later, handoff.FOLLOWUP_FILES), self.proof['files'])
        self.assertNotEqual(handoff.archive(repo, later, handoff.FOLLOWUP_FILES), data)
        self.assertFalse(handoff.followup_delivery(repo, later, self.queue)['matches_tree'])
        self.assertEqual(Path(handoff.run(self.root, tool_followup=True)['archive']).read_bytes(), data)

    def test_shallow_checkout_can_reproduce_an_unchanged_followup_tree(self):
        data = self.qualify_followup()
        shallow = self.root / 'shallow'
        self.git('clone', '--quiet', '--no-local', '--depth=1', str(self.root), str(shallow))
        repo = handoff.Snapshot(shallow)
        self.assertEqual(repo.git('rev-list', '--count', 'HEAD').strip(), b'1')
        result = handoff.run(shallow, tool_followup=True)
        self.assertEqual(Path(result['archive']).read_bytes(), data)
        self.assertEqual(result, handoff.run(shallow, check=Path(result['archive']), tool_followup=True))

    def test_followup_read_only_check_rejects_mixing_and_damage(self):
        data = self.qualify_followup()
        candidate = self.root / 'received'
        with patch.object(handoff, 'archive', side_effect=AssertionError):
            candidate.write_bytes(data)
            value = handoff.run(self.root, check=candidate, tool_followup=True)
            self.assertEqual(value['sha256'], self.followup['sha256'])
            with self.assertRaisesRegex(ValueError, 'SHA-256'):
                handoff.run(self.root, check=candidate)
            for bad in (self.data, data[:-1], data + b'x'):
                candidate.write_bytes(bad)
                with self.assertRaisesRegex(ValueError, 'SHA-256'):
                    handoff.run(self.root, check=candidate, tool_followup=True)
        self.assertFalse(self.target.parent.parent.exists())

    def test_followup_refuses_changed_pin_or_missing_member(self):
        self.qualify_followup()
        self.followup['source_commit'] = self.source
        self.write(handoff.GOALS, dict(execution_queue=self.queue))
        self.commit()
        with self.assertRaisesRegex(ValueError, 'source commit'):
            handoff.run(self.root, tool_followup=True)
        self.proof['source_commit'] = self.source
        stage = 'docs/evidence/test-followup/'
        readback = stage + 'readback.json'
        receipt = json.loads((self.root / (stage + 'change-validation.json')).read_bytes())
        del self.proof['files']['tools/serve_responses/tool_input_recovery.mjs']
        receipt['artifacts'][readback] = self.write(readback, self.proof)
        self.write(stage + 'change-validation.json', receipt)
        self.commit()
        with self.assertRaisesRegex(ValueError, 'sources'):
            handoff.run(self.root, tool_followup=True)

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

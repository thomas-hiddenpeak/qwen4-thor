"""Exercise the Markdown gate with real diffs and the published Serve examples."""
import json
from pathlib import Path
import re
import shlex
import subprocess
import tempfile
import unittest

from tools.ci import check_change, documents
from tools.ci import client_handoff as clients

ROOT = Path(__file__).resolve().parents[2]


class DocumentChanges(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.git('init', '-q')
        self.git('config', 'user.name', 'Document test')
        self.git('config', 'user.email', 'test@example.invalid')
        self.log = 'docs/log/2026-12-17.md'
        self.guide = 'docs/guide.md'
        self.write('README.md', '[old](absent.md)\n[go](docs/guide.md#使用)\n')
        self.write(self.guide, '# 使用\n\n## A `test`\n## A test\n')
        self.write(self.log, '# 2026-12-17\n\n## Original\n\nKeep  this.\n')
        self.base = self.commit()

    def git(self, *args):
        return subprocess.check_output(['git', *args], cwd=self.root).decode().strip()

    def write(self, name, text):
        path = self.root / name
        path.parent.mkdir(exist_ok=True, parents=True)
        path.write_text(text)

    def commit(self):
        self.git('add', '.')
        self.git('commit', '-qm', 'fixture')
        return self.git('rev-parse', 'HEAD')

    def check(self):
        head = self.commit()
        paths = check_change.changed(self.base, head, self.root)
        check_change.check_documents(paths, self.base, head, self.root)

    def test_local_and_encoded_links_code_and_historical_debt(self):
        with (self.root / 'README.md').open('a') as stream:
            stream.write('## Use\n[local](#use) [go](docs/guide.md#%E4%BD%BF%E7%94%A8)\n'
                         '[repeat](docs/guide.md#a-test-1) [web](https://example.org/#absent)\n'
                         '`[inline](#absent)`\n```md\n[example](#wrong)\n```\n')
        self.check()

    def test_sdk_links_follow_the_selected_delivery_not_just_existing_files(self):
        for version in ('older', 'newer'):
            self.write(f'docs/evidence/{version}/README.md', '# Package')
            self.write(f'docs/evidence/{version}/readback.json', '{}')
        def goals(version):
            row = dict(package=clients.PROJECT_TITLE.package, reader_delivery=f'evidence/{version}/README.md')
            self.write(documents.SERVE_GOALS, json.dumps(dict(
                execution_queue=dict(project_title_client_handoff=row))))
        def guide(version, proof):
            self.write(documents.SDK_GUIDE,
                       '| Package | Guide | Proof |\n|---|---|---|\n'
                       f'| `{clients.PROJECT_TITLE.package}` | [Guide](evidence/{version}/README.md) | '
                       f'[Proof](evidence/{proof}/readback.json) |\n'
                       'Earlier example [old](evidence/older/readback.json)\n')
        goals('older')
        guide('older', 'older')
        head = self.commit()
        def check():
            documents.check(self.root, check_change.changed(self.base, head, self.root), self.base, head)
        check()
        self.base = head
        goals('newer')
        head = self.commit()
        with self.assertRaisesRegex(ValueError, clients.PROJECT_TITLE.package):
            check()
        self.base = head
        guide('newer', 'older')
        head = self.commit()
        with self.assertRaisesRegex(ValueError, clients.PROJECT_TITLE.package):
            check()
        guide('newer', 'newer')
        head = self.commit()
        check()
        self.base = head
        guide_text = (self.root / documents.SDK_GUIDE).read_text()
        self.write(documents.SDK_GUIDE, '```md\n' + guide_text + '```\n')
        head = self.commit()
        with self.assertRaisesRegex(ValueError, clients.PROJECT_TITLE.package):
            check()
        (self.root / documents.SDK_GUIDE).unlink()
        head = self.commit()
        with self.assertRaisesRegex(ValueError, clients.PROJECT_TITLE.package):
            check()

    def test_sdk_directory_table_cannot_keep_an_unregistered_package(self):
        self.write(documents.SERVE_GOALS, '{"execution_queue": {}}')
        self.write(documents.SDK_GUIDE, '# Older snapshot\n')
        self.base = self.commit()
        for client in (clients.FOLLOWUP, clients.PROJECT_TITLE):
            with self.subTest(client=client.key):
                self.write(documents.SDK_GUIDE, f'| `{client.package}` | [a](evidence/previous/README.md) | '
                           '[b](evidence/previous/readback.json) |\n')
                self.write('docs/evidence/previous/README.md', 'guide')
                self.write('docs/evidence/previous/readback.json', '{}')
                row = dict(package=client.package, reader_delivery='evidence/previous/README.md')
                self.write(documents.SERVE_GOALS, json.dumps(dict(execution_queue={client.key: row})))
                before = self.commit()
                documents.check(self.root, {documents.SDK_GUIDE, documents.SERVE_GOALS}, self.base, before)
                self.write(documents.SERVE_GOALS, '{"execution_queue": {}}')
                after = self.commit()
                with self.assertRaisesRegex(ValueError, 'unregistered'):
                    documents.check(self.root, {documents.SERVE_GOALS}, before, after)
                self.write(documents.SDK_GUIDE, '# Older snapshot\n')
                documents.check(self.root, {documents.SDK_GUIDE}, after, self.commit())

    def test_changed_fragment_on_existing_target(self):
        self.write('README.md', '[go](docs/guide.md#absent)\n')
        with self.assertRaisesRegex(ValueError, 'no heading'):
            self.check()

    def test_removed_heading_breaks_an_unchanged_referrer(self):
        self.write(self.guide, '# Changed\n')
        with self.assertRaisesRegex(ValueError, 'README.md.*guide.md#使用'):
            self.check()

    def test_evidence_attributes_do_not_hide_a_markdown_referrer(self):
        self.write('.gitattributes', 'README.md binary\n')
        self.base = self.commit()
        self.write(self.guide, '# Changed\n')
        with self.assertRaisesRegex(ValueError, 'README.md.*guide.md#使用'):
            self.check()

    def test_removed_target_even_if_name_used_without_fragment(self):
        self.write('README.md', '[guide](docs/guide.md)\n')
        self.base = self.commit()
        (self.root / self.guide).unlink()
        with self.assertRaisesRegex(ValueError, 'README.md.*guide.md'):
            self.check()

    def test_renamed_heading_and_updated_link_can_land_together(self):
        self.write('README.md', '[go](docs/guide.md#usage)\n')
        self.write(self.guide, '# Usage\n')
        self.check()

    def test_untracked_file_does_not_satisfy_a_link(self):
        self.write(self.guide, '# 使用\n[local](untracked.md)\n')
        head = self.commit()
        self.write('docs/untracked.md', 'untracked')
        with self.assertRaisesRegex(ValueError, 'no target'):
            documents.check(self.root, [self.guide], self.base, head)

    def test_encoded_parent_escape_fails(self):
        self.write('README.md', '[outside](%2E%2E/private)\n')
        with self.assertRaisesRegex(ValueError, 'leaves the repository'):
            self.check()

    def test_log_only_accepts_new_entries_at_top(self):
        original = (self.root / self.log).read_text()
        self.write(self.log, original.replace('## Original', '## Today\n\nNew\n\n## Original'))
        self.check()
        for changed in (original.replace('  ', ' '), original + 'later\n', None):
            with self.subTest(changed=changed), self.assertRaisesRegex(ValueError, 'daily log'):
                if changed is None:
                    (self.root / self.log).unlink()
                else:
                    self.write(self.log, changed)
                self.check()


class PublishedExamples(unittest.TestCase):
    def test_example_selection_keeps_source_requirements(self):
        command = check_change.unit_for('tools/ci/test_documents.py')
        for guide in ('README.md', 'README.zh-CN.md', 'docs/AGENT_CACHE_INTEGRATION.md'):
            self.assertIn(command, check_change.select([guide])[0])
        for path in check_change.DOC_EXAMPLES:
            jobs, _, needs = check_change.select([path])
            self.assertIn(command, jobs)
            if path.startswith('src/'):
                self.assertEqual(needs[path], check_change.level_for(path))
        self.assertNotIn(command, check_change.select(['docs/STATUS.md'])[0])

    def test_standalone_cache_demo_handoff(self):
        script = 'tools/examples/agent_cache_demo.py'
        self.assertFalse((ROOT / script).exists())
        guide = (ROOT / 'docs/AGENT_CACHE_INTEGRATION.md').read_text()
        source = 'https://github.com/thomas-hiddenpeak/qwen4-thor-tools/blob/'
        revision = re.search(re.escape(source) + r'([0-9a-f]{40})/' +
                             re.escape(script) + r'\)', guide)
        self.assertIsNotNone(revision)
        for readme in ('README.md', 'README.zh-CN.md'):
            self.assertIn(source + revision[1] + '/' + readme, (ROOT / readme).read_text())
        # The two commands run from the tools checkout and share a private group.
        commands = [shlex.split(line) for line in guide.replace('\\\n', ' ').splitlines()
                    if line.startswith('python3 ') and script in line]
        self.assertEqual([cmd[:4] for cmd in commands],
                         [['python3', '-IB', script, op] for op in ('prepare', 'run')])
        prepare, run = commands
        self.assertEqual(prepare[prepare.index('--model-dir') + 1], '$MODEL_DIR')
        self.assertEqual(prepare[prepare.index('--directory') + 1],
                         run[run.index('--directory') + 1])
        self.assertIn('--base-url', run)

    def test_serve_options(self):
        usage = (ROOT / 'docs/SERVE_USAGE.md').read_text()
        parser = (ROOT / 'src/server/server_options.cpp').read_text()
        available = set(re.findall(r'\bkey\s*[!=]=\s*"(--[\w-]+)"', parser))
        table = usage.split('| 参数 |', 1)[1].split('\n\n', 1)[0]
        options = {flag for row in table.splitlines() if row.startswith('|')
                   for flag in re.findall(r'--[a-z][\w-]*', row.split('|')[1])}
        self.assertIn('--host', options)
        self.assertFalse(options - available, f'Unknown Serve options: {options - available}')

    def check_example(self, guide):
        section = guide.split('## Chat 提示缓存\n', 1)[1].split('\n## ', 1)[0]
        message = json.loads(section.split('```json\n', 1)[1].split('\n```', 1)[0])
        contract = (ROOT / 'src/server/chat_contract.cpp').read_text()
        policy = (ROOT / 'src/server/prompt_cache_policy.cpp').read_text()
        fields = re.findall(r'InputFields\(\s*part,\s*\{([^}]+)\}', contract)
        text_fields, = [set(re.findall(r'"(\w+)"', f)) for f in fields if '"text"' in f]
        ttl = set(re.findall(r'value\.str\s*!=\s*"(\w+)"', policy.split('int PrefixCount')[0]))
        markers = []
        for part in message['content']:
            self.assertEqual(part['type'], 'text')
            self.assertFalse(part.keys() - text_fields, f'Unknown Chat field in {part}')
            if 'prompt_cache_breakpoint' in part:
                markers.append(part['prompt_cache_breakpoint'])
        self.assertTrue(markers)
        for marker in markers:
            self.assertEqual(set(marker), {'mode', 'ttl'})
            self.assertEqual(marker['mode'], 'explicit')
            self.assertIn(marker['ttl'], ttl)

    def test_chat_cache_example_matches_text_fields_and_ttl(self):
        guide = (ROOT / 'docs/SERVE_API_GUIDE.md').read_text()
        self.check_example(guide)
        with self.assertRaisesRegex(AssertionError, 'Unknown Chat field'):
            self.check_example(guide.replace('prompt_cache_breakpoint', 'cache_control'))
        with self.assertRaises(AssertionError):
            self.check_example(guide.replace('"30m"', '"30d"'))

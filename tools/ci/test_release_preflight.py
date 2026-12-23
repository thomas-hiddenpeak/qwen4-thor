import hashlib
import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from tools.ci import release_preflight as preflight
from tools.project_tasks import protocol, store


class TaskTransitionTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.enterContext(patch.object(store, 'ROOT', self.root))
        self.template = 'e' * 64
        self.old = self.packages('old', 'a', 'b')
        self.new = self.packages('new', 'c', 'd')
        self.proof = 'docs/evidence/project-pair/records.tar.gz'
        self.pin = self.write(self.proof, b'archive')
        self.registry()

    def write(self, name, value):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(value if isinstance(value, bytes) else json.dumps(value).encode())
        return preflight.package.sha(path)

    def packages(self, name, primary, fallback, model='main', sources=None, parents=None):
        result = {}
        for role, code in [('primary', primary * 64), ('fallback', fallback * 64)]:
            path = Path(name, role)
            binary = self.write(path / 'engine/q4t', str(path).encode())
            extra = {}
            if sources is not None:
                pin = self.write(path / 'engine/hosted-shell/engine-sources.json', sources[role])
                extra['hosted_shell'] = dict(engine_sha256=binary, source_manifest_sha256=pin)
                code = preflight.protocol_hash(sources[role])
            chat = dict(model=model, template={'reference_sha256': self.template},
                        protocol_sha256=code, protocol_source_sha256=code)
            release = {'chat_protocol': chat}
            if parents:
                release['native_source_commit'] = parents[role]
            meta = self.write(path / 'engine/q4t.release.json', release)
            inner = self.write(path / 'engine/manifest.json', dict(
                protocol_sha256=code, files={'q4t.release.json': meta, 'q4t': binary}, **extra))
            outer = self.write(path / 'manifest.json', {'engine_manifest_sha256': inner})
            result[role] = dict(role=role, package=str(self.root / path), manifest_sha256=outer,
                                protocol=code, binary=binary)
            if parents:
                result[role]['native_source'] = parents[role]
        return result

    def registry(self, *edges):
        grants = [dict(contract=protocol.CONTRACT, model='main', template_sha256=self.template,
                       from_protocol_sha256=a * 64, to_protocol_sha256=b * 64, release=a + b,
                       evidence=self.proof, archive_sha256=self.pin, basis='reviewed read-only query')
                  for a, b in edges]
        return self.write(protocol.REGISTRY, dict(format='q4t.project.task.protocols.v1', releases=grants))

    def report(self):
        return preflight.task_transitions(self.old, self.new)

    def prepare_preview(self):
        self.primary = {'common': self.write('src/common', b'one'),
                        'score': self.write('src/score', b'first')}
        self.fallback = dict(self.primary, score=self.write('alt/score', b'second'))
        self.old = self.packages('issued', '', '', sources={
            'primary': self.primary, 'fallback': self.fallback})
        self.current = dict(self.primary, common=self.write('src/common', b'two'))
        self.write('alt/common', b'two')
        self.alternate = dict(self.current, score=self.fallback['score'])
        self.write('inputs.json', self.current)
        self.write('fallback.json', self.alternate)
        self.new = self.packages('built', '', '', sources={
            'primary': self.current, 'fallback': self.alternate})

    def preview(self, **kwargs):
        return preflight.preview_task_transitions(
            self.old, self.root/'src', self.root/'inputs.json', **kwargs)

    def test_projection_matches_sealed_roles_but_never_supplies_grants(self):
        self.prepare_preview()
        report = self.preview()
        self.assertFalse(report['candidate_packages_verified'])
        self.assertNotIn('candidate', report['manifests'])
        self.assertEqual(report['retained_fallback_inputs'], {'score': self.fallback['score']})
        self.assertEqual(report['changes'], {'common': self.current['common']})
        self.assertEqual(report['bindings'], self.report()['bindings'])
        report.update(needs_review=0, transitions=[])
        verified = preflight.task_transitions(self.old, self.new, preview=report)
        self.assertEqual(verified['needs_review'], 6)
        self.assertEqual(len(verified['transitions']), 6)

    def test_stale_package_members_and_changed_source_cannot_be_projected(self):
        self.prepare_preview()
        self.write('src/common', b'not reviewed')
        with self.assertRaisesRegex(ValueError, 'recorded digest'):
            self.preview()
        self.write('src/common', b'two')
        self.write('issued/fallback/engine/hosted-shell/engine-sources.json', self.primary)
        with self.assertRaisesRegex(ValueError, 'recorded digest'):
            self.preview()

    def test_overlapping_or_missing_files_require_the_independent_tree(self):
        self.prepare_preview()
        self.write('inputs.json', {'common': self.current['common']})
        with self.assertRaisesRegex(ValueError, 'source membership'):
            self.preview()
        self.current['score'] = self.write('src/score', b'third')
        self.write('inputs.json', self.current)
        with self.assertRaisesRegex(ValueError, 'role-specific'):
            self.preview()
        independent = self.preview(fallback_root=self.root/'alt',
                                   fallback_manifest=self.root/'fallback.json')
        self.assertEqual(independent['bindings']['candidate']['fallback'],
                         self.report()['bindings']['candidate']['fallback'])
        with self.assertRaisesRegex(ValueError, 'differ from preview'):
            preflight.task_transitions(self.old, self.new, preview=independent)

    def test_independent_trees_work_without_packaged_source_manifests(self):
        original = self.old
        self.prepare_preview()
        self.old = original
        with self.assertRaisesRegex(ValueError, 'Missing engine-bound'):
            self.preview()
        with self.assertRaisesRegex(ValueError, 'both fallback'):
            self.preview(fallback_root=self.root/'alt')
        options = dict(fallback_root=self.root/'alt', fallback_manifest=self.root/'fallback.json')
        self.assertEqual(self.preview(**options)['bindings'], self.report()['bindings'])
        self.write('alt/common', b'unreviewed')
        with self.assertRaisesRegex(ValueError, 'recorded digest'):
            self.preview(**options)

    def test_sealed_model_template_and_both_previous_manifest_pins_are_checked(self):
        self.prepare_preview()
        plan = self.preview()
        for role in ('primary', 'fallback'):
            plan['manifests']['previous'][role] = 'a'*64
            with self.assertRaisesRegex(ValueError, 'differ from preview'):
                preflight.task_transitions(self.old, self.new, preview=plan)
            plan = self.preview()
        for field in ('model', 'template_sha256', 'protocol_sha256'):
            plan['bindings']['candidate']['fallback'][field] = 'c'*64
            with self.assertRaisesRegex(ValueError, 'differ from preview'):
                preflight.task_transitions(self.old, self.new, preview=plan)
            plan = self.preview()

    def test_primary_grant_cannot_hide_unreviewed_fallback_or_reverse(self):
        pin = self.registry('ac', 'cd')
        result = self.report()
        self.assertEqual(result['registry_sha256'], pin)
        self.assertEqual((len(result['transitions']), result['needs_review']), (6, 4))
        edges = {(r['source'], r['target']): r for r in result['transitions']}
        self.assertEqual(edges['previous/primary', 'candidate/primary']['release'], 'ac')
        self.assertEqual(edges['candidate/primary', 'candidate/fallback']['release'], 'cd')
        self.assertEqual(edges['candidate/fallback', 'candidate/primary']['reason'], 'protocol_unsupported')
        self.registry('ac', 'ad', 'bc', 'bd', 'cd', 'dc')
        self.assertEqual(self.report()['needs_review'], 0)

    def test_missing_changed_and_duplicate_evidence_cannot_count_as_coverage(self):
        self.registry('ac', 'ac')
        self.assertEqual(self.report()['needs_review'], 6)
        self.registry('ac')
        self.write(self.proof, b'modified')
        self.assertEqual(self.report()['transitions'][0]['reason'], 'archive_mismatch')
        (self.root / self.proof).unlink()
        self.assertEqual(self.report()['transitions'][0]['reason'], 'missing_archive')

    def test_identical_protocol_does_not_override_model_or_template(self):
        self.new = self.packages('new', 'a', 'b')
        self.assertEqual(self.report()['needs_review'], 4)
        self.new = self.packages('new', 'a', 'b', model='other')
        self.assertEqual(self.report()['needs_review'], 6)
        self.template = 'f' * 64
        self.new = self.packages('new', 'a', 'b')
        self.assertEqual(self.report()['needs_review'], 6)

    def test_refuse_swapped_roles_stale_protocol_and_tampered_package(self):
        self.new['primary'], self.new['fallback'] = self.new['fallback'], self.new['primary']
        with self.assertRaises(ValueError):
            self.report()
        self.new = self.packages('new', 'c', 'd')
        self.new['primary']['protocol'] = 'a' * 64
        with self.assertRaises(ValueError):
            self.report()
        self.new['primary']['protocol'] = 'c' * 64
        self.write('new/fallback/engine/q4t.release.json', {})
        with self.assertRaises(ValueError):
            self.report()


    def native_commit(self, score, *, parent=None, header=b'old', new=False, executable=False):
        def git(*args):
            return subprocess.check_output(['git', '-C', self.root, '-c', 'user.name=test',
                                             '-c', 'user.email=test@example.net', *args],
                                            text=True).strip()

        git('init', '-q')
        self.write('CMakeLists.txt', b'build')
        self.write('include/work.h', header)
        self.write('src/score', score)
        self.write('src/common', b'new' if new else b'old')
        self.write('tools/check', b'helper')
        if new:
            (self.root / 'tests/old').unlink(missing_ok=True)
            self.write('tests/new', b'replacement')
        else:
            self.write('tests/old', b'prior')
        git('add', 'CMakeLists.txt', 'include', 'src', 'tools', 'tests')
        git('update-index', '--chmod=+x' if executable else '--chmod=-x', 'tools/check')
        lineage = ['-p', parent] if parent else []
        return git('commit-tree', git('write-tree'), *lineage, '-m', 'role')

    def native_fixture(self, *, fallback_header=b'old', retiring=False, suffix=b''):
        self.parents = {'primary': self.native_commit(b'primary'+suffix),
                        'fallback': self.native_commit(b'fallback'+suffix, header=fallback_header)}
        self.repos = {role: self.root for role in self.parents}
        pin = lambda data: hashlib.sha256(data).hexdigest()
        maps = {role: {'src/common': pin(b'old'), 'src/score': pin(role.encode()+suffix)}
                for role in self.parents}
        if retiring:
            for inputs in maps.values():
                inputs['tests/old'] = pin(b'prior')
        self.old = self.packages('issued', '', '', sources=maps, parents=self.parents)
        self.publication = dict(publication_revision=41, **preflight.package_pins(self.old))
        self.sources = {'src/common': pin(b'new'), 'src/score': pin(b'primary')}
        self.write('inputs.json', self.sources)
        self.tip = self.native_commit(b'primary', parent=self.parents['primary'],
                                      new=True, header=b'new', executable=True)

    def plan(self, *, fallback_manifest=None, fallback_commit=None):
        return preflight.plan_native(self.publication, self.old, self.repos, self.tip,
                                     self.root / 'inputs.json', self.root,
                                     fallback_manifest=fallback_manifest, fallback_commit=fallback_commit)

    def paired_edit(self, primary=b'primary\nnew\n', fallback=b'fallback\nnew\n',
                    *, parent='fallback', header=b'new'):
        self.native_fixture(suffix=b'\nold\n')
        self.tip = self.native_commit(primary, parent=self.tip, header=b'new', new=True, executable=True)
        self.write('inputs.json', self.sources | {'src/score': hashlib.sha256(primary).hexdigest()})
        self.write('alternate.json', self.sources | {'src/score': hashlib.sha256(fallback).hexdigest()})
        commit = self.native_commit(fallback, parent=self.parents[parent], header=header,
                                    new=True, executable=True)
        return dict(fallback_manifest=self.root/'alternate.json', fallback_commit=commit)

    def test_native_independent_commit_preserves_role_edit_next_to_shared_fix(self):
        options = self.paired_edit()
        with self.assertRaisesRegex(ValueError, 'role-specific'):
            self.plan(fallback_manifest=options['fallback_manifest'])
        with self.assertRaisesRegex(ValueError, 'own CMake'):
            self.plan(fallback_commit=options['fallback_commit'])
        plan = self.plan(**options)
        self.assertEqual(plan['format'], 'q4t-native-source-plan-v2')
        preview = plan['preview']
        self.assertFalse(preview['candidate_packages_verified'])
        self.assertEqual(preview['needs_review'], 6)
        self.assertEqual(preview['retained_fallback_inputs'], {})
        row = preview['updated_fallback_inputs']['src/score']
        self.assertEqual(row['edits'], 1)
        for field, text in [('before', b'fallback\nold\n'), ('after', b'fallback\nnew\n')]:
            self.assertEqual(row[field], dict(mode='100644', sha256=hashlib.sha256(text).hexdigest()))
        p = self.native_commit(b'primary\nnew\n', parent=self.parents['primary'],
                               header=b'new', new=True, executable=True)
        preflight.verify_native(plan, 'primary', self.root, p)
        preflight.verify_native(plan, 'fallback', self.root, options['fallback_commit'])
        with self.assertRaisesRegex(ValueError, 'reviewed fallback commit'):
            preflight.verify_native(plan, 'fallback', self.root, p)
        self.write('alternate.json', self.sources)
        with self.assertRaisesRegex(ValueError, 'projection'):
            self.plan(**options)

    def test_native_independent_commit_rejects_missing_or_extra_changes_and_wrong_parent(self):
        for change in [dict(fallback=b'primary\nnew\n'), dict(fallback=b'fallback\nold\n'),
                       dict(fallback=b'fallback\nnew\nextra\n'), dict(header=b'unreviewed'),
                       dict(parent='primary'), dict(primary=b'changed\nnew\n')]:
            with self.subTest(change=change):
                options = self.paired_edit(**change)
                with self.assertRaisesRegex(ValueError, 'reviewed edits|source parent|overlapping'):
                    self.plan(**options)

    def test_role_specific_changes_need_unambiguous_original_ranges(self):
        base, other = b'start\nx\nend\n', b'start\ny\nend\n'
        self.assertEqual(preflight._carry_edits(base, other, b'first\n'+base+b'last\n'),
                         (b'first\n'+other+b'last\n', 1))
        self.assertEqual(preflight._carry_edits(base, b'start\nend\n', base+b'more\n'),
                         (b'start\nend\nmore\n', 1))
        for old, alt, new in [(base, other, base+b'x\n'), (base+b'x\n', other+b'x\n', base),
                              (base, other, b'start\nz\nend\n'), (base, other, base+b'\0'),
                              (base, base+b'insert\n', base+b'more\n')]:
            with self.subTest(old=old, alt=alt, new=new), self.assertRaises(ValueError):
                preflight._carry_edits(old, alt, new)

    def independent_plan(self, primary, fallback):
        self.write('inputs.json', primary)
        self.write('fallback.json', fallback)
        return self.plan(fallback_manifest=self.root / 'fallback.json')

    def test_native_membership_change_requires_both_roles_and_keeps_private_inputs(self):
        self.native_fixture(retiring=True)
        primary = self.sources | {'include/work.h': hashlib.sha256(b'new').hexdigest()}
        private = {'src/score': hashlib.sha256(b'fallback').hexdigest()}
        fallback = primary | private
        self.write('inputs.json', primary)
        with self.assertRaisesRegex(ValueError, 'source membership'):
            self.plan()
        plan = self.independent_plan(primary, fallback)
        preview = plan['preview']
        self.assertEqual(preview['mode'], 'independent')
        self.assertEqual(preview['fallback_source_count'], len(fallback))
        self.assertEqual(preview['removed_inputs'], ['tests/old'])
        self.assertEqual(set(preview['changes']), {'src/common', 'include/work.h'})
        self.assertEqual(preview['retained_fallback_inputs'], private)
        self.assertFalse(preview['candidate_packages_verified'])
        self.assertEqual(preview['needs_review'], 6)
        for role, inputs in [('primary', primary), ('fallback', fallback)]:
            self.assertEqual(preview['bindings']['candidate'][role]['protocol_sha256'],
                             preflight.protocol_hash(inputs))
            commit = self.native_commit(role.encode(), parent=self.parents[role],
                                        header=b'new', new=True, executable=True)
            preflight.verify_native(plan, role, self.root, commit)

    def test_native_second_manifest_cannot_change_shared_or_role_specific_inputs(self):
        self.native_fixture()
        primary = self.sources | {'include/work.h': hashlib.sha256(b'new').hexdigest()}
        private = {'src/score': hashlib.sha256(b'fallback').hexdigest()}
        fallback = primary | private
        for invalid in [primary, self.sources | private, fallback | {'include/work.h': '0' * 64},
                        fallback | {'extra': 'a' * 64}]:
            with self.subTest(invalid=invalid), self.assertRaisesRegex(ValueError, 'projection'):
                self.independent_plan(primary, invalid)
        for invalid in [fallback, {'src/common': primary['src/common']}]:
            with self.assertRaisesRegex(ValueError, 'role-specific'):
                self.independent_plan(invalid, fallback)
        corrupt = primary | {'include/work.h': 'b' * 64}
        with self.assertRaisesRegex(ValueError, 'committed file'):
            self.independent_plan(corrupt, corrupt | private)

    def test_native_both_manifests_cannot_drop_a_live_input_or_skip_a_new_server_header(self):
        self.native_fixture()
        private = {'src/score': hashlib.sha256(b'fallback').hexdigest()}
        with self.assertRaisesRegex(ValueError, 'omits.*src/common'):
            self.independent_plan({'src/score': self.sources['src/score']}, private)
        self.write('src/server/added.h', b'header')
        self.tip = self.native_commit(b'primary', parent=self.tip, new=True, header=b'new')
        with self.assertRaisesRegex(ValueError, 'omits.*added.h'):
            self.independent_plan(self.sources, self.sources | private)
        with self.assertRaisesRegex(ValueError, 'omits.*added.h'):
            self.plan()

    def test_native_delta_includes_nonprotocol_headers_modes_and_moves(self):
        self.native_fixture()
        self.write('include/work.h', b'uncommitted')
        plan = self.plan()
        self.assertEqual(set(plan['changes']),
                         {'src/common', 'include/work.h', 'tools/check', 'tests/old', 'tests/new'})
        self.assertIsNone(plan['changes']['tests/old']['after'])
        self.assertIsNone(plan['changes']['tests/new']['before'])
        self.assertEqual(plan['changes']['tools/check']['after']['mode'], '100755')
        self.assertEqual(set(plan['preview']['changes']), {'src/common'})
        self.assertFalse(plan['preview']['candidate_packages_verified'])
        self.assertEqual(plan['preview']['needs_review'], 6)
        for role in self.parents:
            commit = self.native_commit(role.encode(), parent=self.parents[role],
                                        header=b'new', new=True, executable=True)
            proof = preflight.verify_native(plan, role, self.root, commit)
            self.assertEqual(proof['parent'], self.parents[role])

    def test_native_projection_rejects_overwritten_fallback_stale_header_mode_and_parent(self):
        self.native_fixture()
        plan = self.plan()
        for score, header, mode, parent in [(b'primary', b'new', True, 'fallback'),
                                            (b'fallback', b'old', True, 'fallback'),
                                            (b'fallback', b'new', False, 'fallback'),
                                            (b'fallback', b'new', True, 'primary')]:
            commit = self.native_commit(score, parent=self.parents[parent], new=True,
                                        header=header, executable=mode)
            with self.assertRaisesRegex(ValueError, 'frozen source|source parent'):
                preflight.verify_native(plan, 'fallback', self.root, commit)

    def export_fixture(self):
        self.native_fixture()
        plan = self.plan()
        folder = self.root / 'export'
        folder.mkdir()
        for name in preflight.NATIVE_ROOTS:
            path = self.root / name
            if path.is_dir():
                shutil.copytree(path, folder / name)
            elif path.is_file():
                shutil.copyfile(path, folder / name)
        (folder / 'tools/check').chmod(0o700)
        return folder, lambda: preflight.verify_native(
            plan, 'primary', self.root, self.tip, export_root=folder)

    def test_verify_actual_export_includes_nonprotocol_files_and_modes(self):
        folder, verify = self.export_fixture()
        (folder / 'build').mkdir()
        (folder / 'build/generated').write_bytes(b'output')
        result = verify()
        self.assertEqual(result['files'], result['exported_files'])
        (folder / 'tools/check').chmod(0o600)
        with self.assertRaisesRegex(ValueError, 'differs.*tools/check'):
            verify()
        (folder / 'tools/check').chmod(0o700)
        (folder / 'include/work.h').write_bytes(b'stale')
        with self.assertRaisesRegex(ValueError, 'differs.*work.h'):
            verify()
        (folder / 'include/work.h').unlink()
        with self.assertRaisesRegex(ValueError, 'Missing.*work.h'):
            verify()

    def test_export_rejects_new_headers_and_undeclared_roots(self):
        folder, verify = self.export_fixture()
        for relative in ('include/shadow.h', 'config.h', 'src/old'):
            with self.subTest(relative=relative):
                extra = folder / relative
                extra.write_bytes(b'old')
                with self.assertRaisesRegex(ValueError, 'Unexpected native source'):
                    verify()
                extra.unlink()
        (folder / 'foreign').mkdir()
        with self.assertRaisesRegex(ValueError, 'Unexpected native source directory'):
            verify()

    def test_export_rejects_links_including_root_and_output(self):
        folder, verify = self.export_fixture()
        folder.rename(self.root / 'saved')
        folder.symlink_to(self.root / 'saved', target_is_directory=True)
        with self.assertRaisesRegex(ValueError, 'export directory'):
            verify()
        folder.unlink()
        (self.root / 'saved').rename(folder)
        for relative in ('build', 'src', 'tools/check'):
            with self.subTest(relative=relative):
                path = folder / relative
                if path.is_dir():
                    shutil.rmtree(path)
                else:
                    path.unlink(missing_ok=True)
                path.symlink_to(self.root / relative)
                with self.assertRaisesRegex(ValueError, 'Unexpected native source file'):
                    verify()
                path.unlink()
                if relative == 'src':
                    shutil.copytree(self.root / relative, path)

    def test_native_plan_rejects_unlisted_role_difference(self):
        self.native_fixture(fallback_header=b'role-private')
        with self.assertRaisesRegex(ValueError, 'role-specific'):
            self.plan()

    def test_native_plan_requires_sealed_parent_and_real_manifest_inputs(self):
        self.native_fixture()
        self.write('inputs.json', dict(self.sources, **{'src/common': 'f' * 64}))
        with self.assertRaisesRegex(ValueError, 'committed file'):
            self.plan()
        self.write('inputs.json', self.sources)
        self.old['primary']['native_source'] = self.parents['fallback']
        with self.assertRaisesRegex(ValueError, 'sealed primary'):
            self.plan()
        self.publication['primary'] = self.publication['fallback']
        with self.assertRaisesRegex(ValueError, 'registered pair'):
            self.plan()


class ReleasePreflightTest(unittest.TestCase):
    def write(self, path, value):
        path.parent.mkdir(parents=True, exist_ok=True)
        data = value if isinstance(value, bytes) else json.dumps(value).encode()
        path.write_bytes(data)
        return hashlib.sha256(data).hexdigest()

    def setUp(self):
        temp = self.enterContext(tempfile.TemporaryDirectory())
        self.root = Path(temp)
        self.bundle = self.root / 'registered'
        self.engine = self.bundle / 'engine'
        self.docs = self.root / 'docs'
        self.sources = self.root / 'inputs.json'
        self.native_input = self.root / 'src' / 'file.cpp'
        digest = self.write(self.native_input, b'first')
        self.write(self.sources, {'src/file.cpp': digest})
        protocol = hashlib.sha256(f'src/file.cpp:{digest}\n'.encode()).hexdigest()
        self.binary = self.engine / 'q4t'
        binary_sha = self.write(self.binary, b'program')
        identity = {'binary_sha256': binary_sha, 'protocol_sha256': protocol}
        self.service = {'recovery_profiles': {'profiles': {}, 'qualifications': {}, 'identity': identity}, 'files': {}}
        registry = self.service['recovery_profiles']
        for capacity in ('primary', 'light'):
            name = f'profile-{capacity}.json'
            record = {'profile': capacity, 'identity': identity, 'format': 'fixture'}
            pin = self.write(self.bundle / name, record)
            self.service['files'][name] = pin
            registry['profiles'][capacity] = {'name': capacity}
            registry['qualifications'][capacity] = {'evidence_sha256': pin}
        policy = preflight.package.APPLICATION_DECLARATION_PROFILE
        declarations = {}
        files = {'q4t': binary_sha}
        for member in preflight.package.declaration_files(policy):
            data = member.encode()
            declarations[member] = self.write(self.engine / 'declarations' / member, data)
            files['declarations/' + member] = declarations[member]
            if member.startswith('schemas/'):
                self.write(self.docs / preflight.SCHEMAS[Path(member).stem], data)
        release = {'release_declarations': {'profile': policy, 'files': declarations}}
        files['q4t.release.json'] = self.write(self.engine / 'q4t.release.json', release)
        self.service['engine_manifest_sha256'] = self.write(self.engine / 'manifest.json',
                                                           {'files': files, 'protocol_sha256': protocol})
        self.registration = {'publication_revision': 17, 'primary': self.write(self.bundle / 'manifest.json', self.service)}

    def compare(self, binary=None):
        return preflight.compare(self.registration, 'primary', self.bundle, self.root,
                                 self.sources, self.docs, binary)

    def test_schema_change_does_not_invalidate_unchanged_program(self):
        self.write(self.docs / preflight.SCHEMAS['application'], b'updated schema')
        result = self.compare(self.binary)
        self.assertEqual(result['program_identity'], 'matching')
        self.assertEqual([n for n,d in result['schemas'].items() if d['changed']], ['schemas/application.json'])

    def test_matching_sources_with_unknown_or_changed_binary(self):
        self.assertEqual(self.compare()['program_identity'], 'awaiting_binary')
        candidate = self.root / 'new-q4t'
        self.write(candidate, b'another build')
        self.assertEqual(self.compare(candidate)['program_identity'], 'changed')

    def test_changed_protocol_decidable_before_build(self):
        digest = self.write(self.native_input, b'next')
        self.write(self.sources, {'src/file.cpp': digest})
        result = self.compare()
        self.assertEqual(result['program_identity'], 'changed')
        self.assertIsNone(result['candidate_engine'])
        self.assertEqual(set(result['registered_capacity_records']), {'primary', 'light'})

    def test_stale_configure_rejected(self):
        self.write(self.native_input, b'later edit')
        with self.assertRaisesRegex(ValueError, 'recorded digest'):
            self.compare()

    def test_mismatched_package_rejected(self):
        self.registration['primary'] = '0' * 64
        with self.assertRaisesRegex(ValueError, 'recorded digest'):
            self.compare()

    def test_resealed_wrong_capacity_rejected(self):
        wrong = self.service['files']['profile-light.json']
        self.service['recovery_profiles']['qualifications']['primary']['evidence_sha256'] = wrong
        self.registration['primary'] = self.write(self.bundle / 'manifest.json', self.service)
        with self.assertRaisesRegex(ValueError, 'different capacity'):
            self.compare()

    def test_modified_packaged_schema_rejected(self):
        self.write(self.engine / 'declarations/schemas/openapi.json', b'unrecorded')
        with self.assertRaisesRegex(ValueError, 'recorded digest'):
            self.compare()

    def test_sealed_members_match_the_frozen_schema_directory(self):
        result = preflight.verify_seal(self.bundle, self.registration['primary'], self.docs)
        self.assertEqual(len(result['schemas']), 11)
        self.assertEqual(result['schemas']['schemas/message.json'],
                         preflight.package.sha(self.docs / preflight.SCHEMAS['message']))

    def test_consistently_sealed_old_message_schema_is_rejected(self):
        self.write(self.docs / preflight.SCHEMAS['message'], b'updated message schema')
        with self.assertRaisesRegex(ValueError, r'Frozen schemas differ.*schemas/message.json'):
            preflight.verify_seal(self.bundle, self.registration['primary'], self.docs)

    def test_sealed_profile_and_outer_digest_are_independently_pinned(self):
        with self.assertRaisesRegex(ValueError, 'Expected declarations'):
            preflight.verify_seal(self.bundle, self.registration['primary'], self.docs,
                                  preflight.package.DECLARATION_PROFILE)
        with self.assertRaisesRegex(ValueError, 'recorded digest'):
            preflight.verify_seal(self.bundle, '0' * 64, self.docs)

    def distribution_pair(self):
        self.reader = preflight.package.RESPONSE_READERS['programmatic_tools']
        self.module = 'tools/serve_recovery/host_systemd.py'
        self.repo = self.root / 'frozen'
        self.repo.mkdir()
        self.write(self.repo / self.reader, b'qualified reader')
        self.write(self.repo / self.module, b'qualified manager')
        subprocess.run(['git', 'init', '-q', self.repo], check=True)
        git = ['git', '-C', str(self.repo)]
        subprocess.run([*git, 'add', 'tools'], check=True)
        subprocess.run([*git, '-c', 'user.name=Test', '-c', 'user.email=test@localhost',
                        'commit', '-qm', 'qualified sources'], check=True)
        self.commit = subprocess.check_output([*git, 'rev-parse', 'HEAD'], text=True).strip()
        self.packages = {}
        for role in ('primary', 'fallback'):
            package = self.root / role
            shutil.copytree(self.bundle, package)
            engine = package / 'engine'
            service = preflight.package.read(package / 'manifest.json')
            core = preflight.package.read(engine / 'manifest.json')
            release = preflight.package.read(engine / 'q4t.release.json')
            release.update(role=role, chat_protocol={'responses': {'programmatic_tools': {'enabled': True}}})
            core['files']['q4t.release.json'] = self.write(engine / 'q4t.release.json', release)
            core['response_sdk_readers'] = {self.reader: self.write(engine / 'clients' / self.reader, b'old reader')}
            path = 'source/' + self.module
            for directory, manifest in ((package, service), (engine, core)):
                manifest['files'][path] = self.write(directory / path, b'old manager')
            service['engine_manifest_sha256'] = self.write(engine / 'manifest.json', core)
            pin = self.write(package / 'manifest.json', service)
            self.registration[role] = pin
            self.packages[role] = {'package': str(package), 'manifest_sha256': pin}
        return preflight.plan_distribution(self.registration, self.packages, self.commit, self.repo)

    def reseal(self, role, *, omit=None, extra=None, client_commit=None):
        package = self.root / role
        engine = package / 'engine'
        service = preflight.package.read(package / 'manifest.json')
        core = preflight.package.read(engine / 'manifest.json')
        members = [(package, service['files'], 'source/' + self.module, self.module),
                   (engine, core['files'], 'source/' + self.module, self.module),
                   (engine / 'clients', core['response_sdk_readers'], self.reader, self.reader)]
        for directory, pins, member, source in members:
            path = directory / member
            if path.relative_to(package).as_posix() == omit:
                del pins[member]
                path.unlink()
            else:
                pins[member] = self.write(path, (self.repo / source).read_bytes())
        if extra:
            service['files'][extra] = self.write(package / extra, b'extra source')
        # A rebuilt program records which role's release it inherited.
        release = preflight.package.read(engine / 'q4t.release.json')
        if client_commit is not None:
            release['client_distribution_source_commit'] = client_commit
        release['inherited_release'] = {'sha256': core['files']['q4t.release.json']}
        core['files']['q4t.release.json'] = self.write(engine / 'q4t.release.json', release)
        service['engine_manifest_sha256'] = self.write(engine / 'manifest.json', core)
        return self.write(package / 'manifest.json', service)

    def client_fixture(self, role, *, fresh=False):
        """Build a terminal-only or compact fixture with independently chosen inventory."""
        pkg = preflight.package
        directory = self.root / role
        engine = directory / 'engine'
        service = pkg.read(directory / 'manifest.json')
        core = pkg.read(engine / 'manifest.json')
        metadata = pkg.read(engine / 'q4t.release.json')
        compact = role == 'primary'
        responses = metadata['chat_protocol']['responses']
        responses.update(stream=True, compaction=dict(enabled=compact))
        readers = [self.reader]
        terminal = list(pkg.RESPONSE_TERMINAL_READERS)
        if compact:
            readers.append(pkg.RESPONSE_READERS['compaction'])
            if fresh:
                core['response_sdk_readers_version'] = 2
                readers.extend(pkg.RESPONSE_COMPUTE_READERS)
        elif fresh:
            core['response_terminal_sdk_readers_version'] = 2
            terminal.extend(pkg.RESPONSE_WRITE_READERS)
        for field, names in [('response_sdk_readers', readers), ('response_terminal_sdk_readers', terminal)]:
            core[field] = {}
            for name in names:
                src = self.repo / name
                if not fresh and not src.exists():
                    self.write(src, name.encode())
                core[field][name] = self.write(engine / 'clients' / name, src.read_bytes())
        core['files']['q4t.release.json'] = self.write(engine / 'q4t.release.json', metadata)
        service['engine_manifest_sha256'] = self.write(engine / 'manifest.json', core)
        pin = self.write(directory / 'manifest.json', service)
        if not fresh:
            self.packages[role]['manifest_sha256'] = self.registration[role] = pin
        return pin

    def fresh_fixture(self):
        self.distribution_pair()
        for role in self.packages:
            self.client_fixture(role)
        for name in preflight.package.RESPONSE_COMPUTE_READERS:
            self.write(self.repo / name, name.encode())
        self.write(self.repo / 'tools/serve_service/package.py', Path(preflight.package.__file__).read_bytes())
        return self.freeze_clients()

    def freeze_clients(self):
        git = ['git', '-C', str(self.repo)]
        subprocess.run([*git, 'add', 'tools'], check=True)
        subprocess.run([*git, '-c', 'user.name=Test', '-c', 'user.email=test@localhost',
                        'commit', '-qm', 'reader changes'], check=True)
        return subprocess.check_output([*git, 'rev-parse', 'HEAD'], text=True).strip()

    def test_fresh_inventory_covers_new_readers_on_both_packages_and_checks_seals(self):
        head = self.fresh_fixture()
        plan = preflight.plan_distribution(self.registration, self.packages, head, self.repo, fresh_clients=True)
        self.assertEqual(plan['format'], preflight.FRESH_DISTRIBUTION)
        self.assertEqual(plan['client_commit'], head)
        legacy = preflight.plan_distribution(self.registration, self.packages, head, self.repo)
        for role, names in [('primary', preflight.package.RESPONSE_COMPUTE_READERS),
                            ('fallback', preflight.package.RESPONSE_WRITE_READERS)]:
            row, old = plan['roles'][role], legacy['roles'][role]
            additions = {preflight.CLIENT_ROOT + n for n in names}
            self.assertEqual(row['files'].keys() - old['files'].keys(), additions)
            self.assertEqual(row['changes'], old['changes'] | dict.fromkeys(additions))
            root = self.root / role
            pin = self.reseal(role, client_commit=head)
            with self.assertRaisesRegex(ValueError, 'fresh client inventory'):
                preflight.verify_seal(root, pin, self.docs, distribution=plan, role=role)
            pin = self.client_fixture(role, fresh=True)
            verified = preflight.verify_seal(root, pin, self.docs, distribution=plan, role=role)
            self.assertEqual(verified['distribution']['members'], len(row['files']))
            with self.assertRaisesRegex(ValueError, 'distribution differs'):
                preflight.verify_seal(root, pin, self.docs, distribution=legacy, role=role)
            other = 'primary' if role == 'fallback' else 'fallback'
            with self.assertRaisesRegex(ValueError, 'does not descend'):
                preflight.verify_seal(root, pin, self.docs, distribution=plan, role=other)
            (root / 'engine/clients' / names[0]).unlink()
            with self.assertRaises((OSError, RuntimeError)):
                preflight.verify_seal(root, pin, self.docs, distribution=plan, role=role)

    def test_fresh_inventory_keeps_features_even_if_reader_paths_do_not_change(self):
        head = self.fresh_fixture()
        plan = preflight.plan_distribution(self.registration, self.packages, head, self.repo, fresh_clients=True)
        self.reseal('primary', client_commit=head)
        self.client_fixture('primary', fresh=True)
        pkg = preflight.package
        root = self.root / 'primary'
        engine = root / 'engine'
        service = pkg.read(root / 'manifest.json')
        core = pkg.read(engine / 'manifest.json')
        release = pkg.read(engine / 'q4t.release.json')
        readers = preflight.fresh_client_paths(release)
        responses = release['chat_protocol']['responses']
        for mode in ('programmatic_tools', 'stream'):
            if mode == 'stream':
                responses['programmatic_tools']['enabled'] = True
                responses['stream'] = False
                core['response_sdk_readers'].update(core.pop('response_terminal_sdk_readers'))
            else:
                responses['programmatic_tools']['enabled'] = False
            self.assertEqual(preflight.fresh_client_paths(release), readers)
            core['files']['q4t.release.json'] = self.write(engine / 'q4t.release.json', release)
            service['engine_manifest_sha256'] = self.write(engine / 'manifest.json', core)
            pin = self.write(root / 'manifest.json', service)
            with self.subTest(mode=mode), self.assertRaisesRegex(ValueError, 'client selection'):
                preflight.verify_seal(root, pin, self.docs, distribution=plan, role='primary')

    def test_role_specific_seals_and_proofs_agree_on_the_same_plan(self):
        from tools.ci import release_conditions

        head = self.fresh_fixture()
        plan = preflight.plan_distribution(self.registration, self.packages, head, self.repo, fresh_clients=True)
        source = dict(distribution_plan_sha256=self.write(self.root/'distribution-plan.json', plan),
                      client_sources={}, service_sources={self.module: preflight.package.sha(self.repo/self.module)})
        packages = {}
        for role in self.packages:
            self.reseal(role, client_commit=head)
            pin = self.client_fixture(role, fresh=True)
            root = self.root / role
            preflight.verify_seal(root, pin, self.docs, distribution=plan, role=role)
            engine = preflight.package.read(root / 'manifest.json')['engine_manifest_sha256']
            files = preflight.package.verify_response_readers(root / 'engine', engine)
            packages[role] = dict(parent=self.registration[role], manager=head, client_source=head,
                                  client_files=files, service_sources=source['service_sources'])
            source['client_sources'].update(files)
        proofs = [dict(key='clients', clients=sorted(source['client_sources']), service=[self.module])]

        def check():
            release_conditions.check_members(self.root, packages, source, proofs, plan['publication_revision'])

        check()
        only_primary = 'tools/serve_responses/compact_client.mjs'
        self.assertNotIn(only_primary, packages['fallback']['client_files'])
        for role in packages:
            writer = preflight.package.RESPONSE_WRITE_READERS[0]
            readers = packages[role]['client_files']
            pin = readers.pop(writer)
            with self.assertRaisesRegex(ValueError, 'Incomplete client distribution'):
                check()
            readers[writer] = pin
        source['client_sources']['tools/unused.py'] = 'c'*64
        proofs[0]['clients'].append('tools/unused.py')
        with self.assertRaisesRegex(ValueError, 'not selected'):
            check()
        del source['client_sources']['tools/unused.py']
        proofs[0]['clients'].pop()
        del source['client_sources'][only_primary]
        proofs[0]['clients'].remove(only_primary)
        with self.assertRaisesRegex(ValueError, 'Unrecorded primary client_files'):
            check()

    def test_fresh_inventory_requires_approved_packager_and_full_client_source(self):
        head = self.fresh_fixture()
        args = self.registration, self.packages, head, self.repo
        with self.assertRaisesRegex(ValueError, 'Missing from frozen source'):
            preflight.plan_distribution(*args, fresh_clients=True, client_commit=self.commit)
        writer = preflight.package.RESPONSE_WRITE_READERS[0]
        self.write(self.repo / writer, b'new client version')
        new = self.freeze_clients()
        plan = preflight.plan_distribution(*args, fresh_clients=True, client_commit=new)
        for row in plan['roles'].values():
            self.assertEqual(row['files'][preflight.CLIENT_ROOT + writer], preflight.package.sha(self.repo / writer))
        self.write(self.repo / 'tools/serve_service/package.py', b'other packager')
        with self.assertRaisesRegex(ValueError, 'frozen service source'):
            preflight.plan_distribution(self.registration, self.packages, self.freeze_clients(), self.repo,
                                        fresh_clients=True, client_commit=head)

    def test_fresh_inventory_does_not_require_streaming_or_enable_other_features(self):
        pkg = preflight.package
        self.assertEqual(preflight.fresh_client_paths({}), set())
        metadata = dict(chat_protocol=dict(responses=dict(compaction=dict(enabled=True))))
        names = [*pkg.RESPONSE_READERS.values(), *pkg.RESPONSE_COMPUTE_READERS, *pkg.RESPONSE_TERMINAL_READERS]
        self.assertEqual(preflight.fresh_client_paths(metadata), {preflight.CLIENT_ROOT + n for n in names})
        metadata = dict(chat_protocol=dict(chat=dict(stream=True, stream_include_usage=True),
                                           evals=dict(endpoint='/v1/evals')))
        self.assertEqual(preflight.fresh_client_paths(metadata),
                         {preflight.CLIENT_ROOT + n for n in (*pkg.CHAT_READERS, *pkg.EVAL_READERS)})

    def test_independent_client_pin_excludes_later_reader_and_keeps_manager(self):
        old = self.distribution_pair()
        self.write(self.repo / self.module, b'new manager')
        self.write(self.repo / self.reader, b'later reader')
        git = ['git', '-C', str(self.repo)]
        subprocess.run([*git, '-c', 'user.name=Test', '-c', 'user.email=test@localhost',
                        'commit', '-qam', 'next stage'], check=True)
        newer = subprocess.check_output([*git, 'rev-parse', 'HEAD'], text=True).strip()
        plan = preflight.plan_distribution(self.registration, self.packages, newer,
                                           self.repo, client_commit=self.commit)
        self.assertEqual(plan['format'], 'q4t-incremental-distribution-v3')
        member = 'engine/clients/' + self.reader
        for role in self.packages:
            files = plan['roles'][role]['files']
            self.assertEqual(files[member], old['roles'][role]['files'][member])
            for prefix in ('source/', 'engine/source/'):
                self.assertEqual(files[prefix + self.module], hashlib.sha256(b'new manager').hexdigest())
        pin = self.reseal('primary', client_commit=self.commit)
        with self.assertRaisesRegex(ValueError, 'distribution differs'):
            preflight.verify_seal(self.root / 'primary', pin, self.docs, distribution=plan, role='primary')
        self.write(self.repo / self.reader, b'qualified reader')
        pin = self.reseal('fallback', client_commit=self.commit)
        result = preflight.verify_seal(self.root / 'fallback', pin, self.docs, distribution=plan, role='fallback')
        self.assertEqual(result['distribution']['client_commit'], self.commit)
        self.assertEqual(result['distribution']['source_commit'], newer)
        for bad in (dict(plan, client_commit=newer), dict(plan, client_commit=None),
                    dict(plan, format=old['format']), dict(plan, require_live_workers=True)):
            with self.assertRaises(ValueError):
                preflight.verify_seal(self.root / 'fallback', pin, self.docs, distribution=bad, role='fallback')

    def test_split_pins_do_not_allow_moving_references_or_skip_live_workers(self):
        self.media_plan()
        with self.assertRaisesRegex(ValueError, 'full source commit'):
            preflight.plan_distribution(self.registration, self.packages, self.commit,
                                        self.repo, client_commit='HEAD')
        head = subprocess.check_output(['git', '-C', str(self.repo), 'rev-parse', 'HEAD'],
                                       text=True).strip()
        plan = preflight.plan_distribution(self.registration, self.packages, head, self.repo,
                                           live_worker_record=self.review, client_commit=self.commit)
        self.assertTrue(plan['require_live_workers'])
        self.assertEqual(plan['live_workers']['sha256'], self.record)
        pin = self.media_bundle('fallback', client_commit=self.commit)
        verified = preflight.verify_seal(self.root / 'fallback', pin, self.docs,
                                         distribution=plan, role='fallback')
        self.assertEqual(verified['distribution']['live_workers']['record_sha256'], self.record)
        stale = self.media_bundle('primary', client_commit=self.commit, stale=True)
        with self.assertRaises(ValueError):
            preflight.verify_seal(self.root / 'primary', stale, self.docs, distribution=plan, role='primary')
        del plan['live_workers']
        with self.assertRaisesRegex(ValueError, 'incremental distribution'):
            preflight.verify_seal(self.root / 'fallback', pin, self.docs, distribution=plan, role='fallback')

    def test_registered_bytes_are_compared_to_committed_sources_and_verified_after_reseal(self):
        plan = self.distribution_pair()
        for role in self.packages:
            old = self.registration[role]
            self.assertEqual(len(plan['roles'][role]['changes']), 3)
            self.assertEqual(len(preflight.verify_seal(self.root / role, old, self.docs)['schemas']), 11)
            with self.assertRaisesRegex(ValueError, 'distribution differs') as failure:
                preflight.verify_seal(self.root / role, old, self.docs, distribution=plan, role=role)
            for member in plan['roles'][role]['changes']:
                self.assertIn(member, str(failure.exception))
            pin = self.reseal(role)
            result = preflight.verify_seal(self.root / role, pin, self.docs, distribution=plan, role=role)
            self.assertEqual(result['distribution']['members'], 3)
            other = 'fallback' if role == 'primary' else 'primary'
            with self.assertRaisesRegex(ValueError, 'does not descend'):
                preflight.verify_seal(self.root / role, pin, self.docs, distribution=plan, role=other)

    def test_role_swap_before_planning_and_unregistered_member_changes_are_rejected(self):
        plan = self.distribution_pair()
        for role, options in [('primary', {'omit': 'engine/source/' + self.module}),
                              ('fallback', {'extra': 'source/tools/unreviewed.py'})]:
            pin = self.reseal(role, **options)
            with self.assertRaisesRegex(ValueError, 'distribution differs') as failure:
                preflight.verify_seal(self.root / role, pin, self.docs, distribution=plan, role=role)
            self.assertIn(next(iter(options.values())), str(failure.exception))
        self.packages['primary'] = self.packages['fallback']
        with self.assertRaisesRegex(ValueError, 'differs from registered primary'):
            preflight.plan_distribution(self.registration, self.packages, self.commit, self.repo)

    def test_readers_remain_bound_even_when_the_declared_reader_group_is_dropped(self):
        plan = self.distribution_pair()
        self.reseal('primary')
        package = self.root / 'primary'
        engine = package / 'engine'
        core = preflight.package.read(engine / 'manifest.json')
        release = preflight.package.read(engine / 'q4t.release.json')
        del release['chat_protocol']
        del core['response_sdk_readers']
        (engine / 'clients' / self.reader).unlink()
        core['files']['q4t.release.json'] = self.write(engine / 'q4t.release.json', release)
        service = preflight.package.read(package / 'manifest.json')
        service['engine_manifest_sha256'] = self.write(engine / 'manifest.json', core)
        pin = self.write(package / 'manifest.json', service)
        with self.assertRaisesRegex(ValueError, 'engine/clients/' + self.reader):
            preflight.verify_seal(package, pin, self.docs, distribution=plan, role='primary')

    def test_commit_is_independent_of_working_copy_and_package_bytes_are_checked(self):
        plan = self.distribution_pair()
        (self.repo / self.module).unlink()
        self.assertEqual(preflight.plan_distribution(self.registration, self.packages, self.commit, self.repo), plan)
        with self.assertRaisesRegex(ValueError, 'full source commit'):
            preflight.plan_distribution(self.registration, self.packages, 'HEAD', self.repo)
        path = self.root / 'primary/source' / self.module
        self.write(path, b'drift after packaging')
        with self.assertRaisesRegex(ValueError, 'recorded digest'):
            preflight.plan_distribution(self.registration, self.packages, self.commit, self.repo)
        path.unlink()
        path.symlink_to(self.root / 'fallback/source' / self.module)
        with self.assertRaisesRegex(ValueError, 'Invalid packaged source'):
            preflight.plan_distribution(self.registration, self.packages, self.commit, self.repo)

    def test_sealed_directories_cannot_inject_an_unlisted_module_or_link(self):
        plan = self.distribution_pair()
        pin = self.reseal('fallback')
        package = self.root / 'fallback'
        unknown = package / 'engine/clients/unreviewed.py'
        self.write(unknown, b'undeclared')
        with self.assertRaisesRegex(ValueError, 'Undeclared distribution member'):
            preflight.verify_seal(package, pin, self.docs, distribution=plan, role='fallback')
        unknown.unlink()
        unknown.symlink_to(self.repo / 'tools', target_is_directory=True)
        with self.assertRaisesRegex(ValueError, 'Undeclared distribution member'):
            preflight.verify_seal(package, pin, self.docs, distribution=plan, role='fallback')

    def test_missing_or_symlinked_committed_source_is_refused(self):
        self.distribution_pair()
        with self.assertRaisesRegex(ValueError, 'Missing from frozen source'):
            preflight.source_hashes(self.repo, self.commit, {'tools/missing.py'})
        link = self.repo / 'tools/link.py'
        link.symlink_to(self.repo / self.reader)
        git = ['git', '-C', str(self.repo)]
        subprocess.run([*git, 'add', 'tools/link.py'], check=True)
        subprocess.run([*git, '-c', 'user.name=Test', '-c', 'user.email=test@localhost',
                        'commit', '-qm', 'link'], check=True)
        commit = subprocess.check_output([*git, 'rev-parse', 'HEAD'], text=True).strip()
        with self.assertRaisesRegex(ValueError, 'regular source file'):
            preflight.source_hashes(self.repo, commit, {'tools/link.py'})


    def media_plan(self, *, incomplete=False):
        self.plain = self.distribution_pair()
        self.review = 'docs/evidence/workers.json'
        self.images = {name: b'\x7fELF' + name.encode() for name in preflight.package.LIVE_WORKERS}
        files = {name: hashlib.sha256(data).hexdigest() for name, data in self.images.items()}
        if incomplete:
            files.pop('q4t-sip-media')
        self.record = self.write(self.repo / self.review, {'binaries': files})
        git = ['git', '-C', str(self.repo)]
        subprocess.run([*git, 'add', self.review], check=True)
        subprocess.run([*git, '-c', 'user.name=Test', '-c', 'user.email=test@localhost',
                        'commit', '-qm', 'worker review'], check=True)
        tip = subprocess.check_output([*git, 'rev-parse', 'HEAD'], text=True).strip()
        (self.repo / self.review).unlink()  # A sparse checkout can omit the review.
        return preflight.plan_distribution(self.registration, self.packages, tip, self.repo,
                                           live_worker_record=self.review)

    def media_bundle(self, role, *, stale=False, owner=None, alter_selection=False,
                     alter_release=False, client_commit=None):
        self.reseal(role, client_commit=client_commit)
        bundle = self.root / role
        engine = bundle / 'engine'
        outer = preflight.package.read(bundle / 'manifest.json')
        core = preflight.package.read(engine / 'manifest.json')
        release = preflight.package.read(engine / 'q4t.release.json')
        pins = core['files']
        workers = {}
        for name, data in self.images.items():
            workers[name] = self.write(engine / name, data + (b'old' if stale else b''))
            (engine / name).chmod(0o500)
        selected = dict(profile='q4t-live-workers-v1', engine_sha256=owner or pins['q4t'], files=workers)
        core['live_workers'] = {} if alter_selection else selected
        decision = dict(binary_sha256=pins['q4t'], live_workers=selected)
        pins['acceptance.json'] = self.write(engine / 'acceptance.json', decision)
        release.update(binary_sha256=pins['q4t'], observed_configuration={'live_worker_profile': selected['profile']},
                       acceptance_decision_sha256='0'*64 if alter_release else pins['acceptance.json'])
        pins['q4t.release.json'] = self.write(engine / 'q4t.release.json', release)
        outer['engine_manifest_sha256'] = self.write(engine / 'manifest.json', core)
        return self.write(bundle / 'manifest.json', outer)

    def test_media_plan_checks_both_role_seals_against_the_committed_record(self):
        plan = self.media_plan()
        self.assertEqual(plan['format'], 'q4t-incremental-distribution-v2')
        self.assertEqual(plan['live_workers']['sha256'], self.record)
        for role in self.packages:
            digest = self.media_bundle(role)
            report = preflight.verify_seal(self.root / role, digest, self.docs, distribution=plan, role=role)
            observed = report['distribution']['live_workers']
            self.assertEqual(observed['files'], plan['live_workers']['files'])
            self.assertEqual(observed['record_sha256'], self.record)

    def test_internally_consistent_old_media_fails_only_with_explicit_media_review(self):
        plan = self.media_plan()
        for role in self.packages:
            digest = self.media_bundle(role, stale=True)
            self.assertEqual(self.plain['format'], 'q4t-incremental-distribution-v1')
            preflight.verify_seal(self.root / role, digest, self.docs, distribution=self.plain, role=role)
            with self.assertRaisesRegex(ValueError, 'differ from frozen review'):
                preflight.verify_seal(self.root / role, digest, self.docs, distribution=plan, role=role)

    def test_media_files_must_be_regular_complete_executable_and_unchanged(self):
        plan = self.media_plan()
        bundle = self.root / 'primary'
        digest = self.media_bundle('primary')
        path = bundle / 'engine/q4t-live-sip'
        backup = path.with_suffix('.backup')
        path.rename(backup)

        def verify():
            preflight.verify_seal(bundle, digest, self.docs, distribution=plan, role='primary')
        with self.assertRaises(FileNotFoundError):
            verify()
        path.symlink_to(backup)
        with self.assertRaisesRegex(RuntimeError, 'regular file'):
            verify()
        path.unlink()
        self.write(path, backup.read_bytes())
        path.chmod(0o400)
        with self.assertRaisesRegex(RuntimeError, 'invalid media executable'):
            verify()
        path.chmod(0o700)
        self.write(path, backup.read_bytes() + b'x')
        with self.assertRaisesRegex(RuntimeError, 'identity differs'):
            verify()

    def test_media_qualification_must_match_the_engine_and_acceptance(self):
        plan = self.media_plan()
        for role, opts in [('primary', dict(owner='0'*64)), ('fallback', dict(alter_selection=True))]:
            digest = self.media_bundle(role, **opts)
            with self.assertRaisesRegex((ValueError, RuntimeError), 'qualification'):
                preflight.verify_seal(self.root / role, digest, self.docs, distribution=plan, role=role)

    def test_media_release_cannot_reference_a_different_decision(self):
        plan = self.media_plan()
        digest = self.media_bundle('primary', alter_release=True)
        with self.assertRaisesRegex(ValueError, 'acceptance decision'):
            preflight.verify_seal(self.root / 'primary', digest, self.docs, distribution=plan, role='primary')

    def test_incomplete_committed_live_review_is_not_a_plan(self):
        with self.assertRaisesRegex(ValueError, 'all three'):
            self.media_plan(incomplete=True)
        for bad in ('outside.json', 'docs/evidence/../outside.json', 'docs/evidence/missing.json'):
            with self.assertRaises(ValueError):
                preflight.live_worker_plan(self.repo, self.commit, bad)

    def test_downgrading_a_scoped_plan_cannot_skip_live_verification(self):
        plan = self.media_plan()
        digest = self.media_bundle('primary')
        for invalid in (dict(plan, format=self.plain['format']), dict(self.plain, format=plan['format']),
                        dict(plan, live_workers=None)):
            with self.assertRaises(ValueError):
                preflight.verify_seal(self.root / 'primary', digest, self.docs, distribution=invalid, role='primary')


if __name__ == '__main__':
    unittest.main()

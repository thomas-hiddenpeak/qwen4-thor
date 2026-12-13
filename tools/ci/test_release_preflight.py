import hashlib
import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from tools.ci import release_preflight as preflight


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

    def reseal(self, role, *, omit=None, extra=None):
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
        release['inherited_release'] = {'sha256': core['files']['q4t.release.json']}
        core['files']['q4t.release.json'] = self.write(engine / 'q4t.release.json', release)
        service['engine_manifest_sha256'] = self.write(engine / 'manifest.json', core)
        return self.write(package / 'manifest.json', service)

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


if __name__ == '__main__':
    unittest.main()

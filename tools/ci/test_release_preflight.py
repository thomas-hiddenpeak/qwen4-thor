import hashlib
import json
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



if __name__ == '__main__':
    unittest.main()

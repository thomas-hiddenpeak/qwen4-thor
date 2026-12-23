import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from tools.serve_audit import bind_publication_release as delivery
from tools.serve_recovery.ledger import LedgerError
from tools.serve_service import package


class PublicationBindingTest(unittest.TestCase):
    def put(self, path, value):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(value))

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        root = Path(directory.name)
        self.build = root / 'build'
        self.state = self.build / 'service-native-state'
        self.source = root / 'tested'
        self.output = root / 'bound.release.json'
        self.origin = root / 'origin.json'
        self.release = root / 'test.release.json'
        self.decision = root / 'test.decision.json'
        self.put(self.decision, {'scope': 'unit fixture'})
        self.put(self.release, {'state': str(self.source), 'service_id': 'test-instance',
                                'package': str(root / 'candidate'), 'manifest_sha256': 'c'*64,
                                'acceptance_record': str(self.decision), 'acceptance_sha256': package.sha(self.decision)})
        self.put(self.origin, {'descriptor': {'package': str(root / 'candidate'), 'manifest_sha256': 'c'*64},
                               'acceptance': {k: {'path': str(p), 'sha256': package.sha(p)}
                                              for k, p in [('release', self.release), ('decision', self.decision)]}})
        self.put(self.build / 'service/manifest.json', {'stage': 'installed'})
        self.put(self.build / 'q4t', 'installed-engine')
        manifest = package.sha(self.build / 'service/manifest.json')
        engine = package.sha(self.build / 'q4t')
        self.prior = {'primary': manifest, 'fallback': 'b'*64, 'engine': engine,
                      'publication_revision': 16, 'desired': 'STOPPED'}
        self.put(self.source / 'service.json', {'service_id': 'test-instance'})
        self.put(self.state / 'service.json', {'service_id': 'deployment', 'manifest_sha256': manifest})
        self.put(self.state / 'ledger.json', {'state': {'desired': 'STOPPED', 'active': {}}})
        self.put(self.state / 'service-publication/policy.json',
                 {'state': {'policy': {'phase': 'stable', 'revision': 16,
                                        'current': {'manifest_sha256': manifest}}}})
        payloads = {k: {'manifest_sha256': self.prior[k]} for k in ('primary', 'fallback')}
        self.put(self.state / 'version-selection/policy.json',
                 {'state': {'policy': {'registry': {'payloads': payloads}}}})
        self.put(self.build / 'service.release.json', {'service_id': 'deployment', 'state': str(self.state),
                                                      'manifest_sha256': manifest, 'engine_binary_sha256': engine})
        self.enterContext(patch.object(delivery.deployment, 'read_descriptor',
                                       side_effect=lambda state: package.read(state / 'service.json')))
        self.enterContext(patch.object(delivery.version_contract, 'payload'))
        self.enterContext(patch.object(delivery.version_contract, 'accepted_fallback'))
        self.check = self.enterContext(patch.object(delivery.publication_files, 'accepted'))

    def bind(self, output=None):
        return delivery.bind(self.origin, package.sha(self.origin), self.build, self.prior, output or self.output)

    def test_rebinds_only_target_and_keeps_original_decision(self):
        digest = package.sha(self.release)
        original = package.read(self.release)
        result = self.bind()
        self.assertEqual([call.args[3] for call in self.check.call_args_list], [self.source, self.state])
        self.assertEqual(package.sha(self.release), digest)
        self.assertEqual(result['service_id'], 'deployment')
        self.assertEqual(result['state'], str(self.state))
        self.assertEqual(result['qualification_origin']['service_id'], 'test-instance')
        self.assertEqual(result['qualification_origin']['release']['sha256'], digest)
        for field in ('package', 'manifest_sha256', 'acceptance_record', 'acceptance_sha256'):
            self.assertEqual(result[field], original[field])
        self.assertEqual(self.bind(), result)

    def test_wrong_predecessor_and_running_target_cannot_produce_output(self):
        self.prior['publication_revision'] += 1
        with self.assertRaisesRegex(ValueError, 'installed registration'):
            self.bind()
        self.prior['publication_revision'] -= 1
        self.put(self.state / 'ledger.json', {'state': {'desired': 'STOPPED', 'active': {'core': 23}}})
        with self.assertRaisesRegex(ValueError, 'must be stopped'):
            self.bind()
        self.assertFalse(self.output.exists())
        self.check.assert_not_called()

    def test_output_cannot_overwrite_original_or_existing_other_release(self):
        digest = package.sha(self.release)
        with self.assertRaisesRegex(ValueError, 'preserve'):
            self.bind(self.release)
        self.assertEqual(package.sha(self.release), digest)
        self.put(self.output, {'existing': True})
        self.output.chmod(0o600)
        with self.assertRaisesRegex(LedgerError, 'immutable metadata changed'):
            self.bind()
        self.assertEqual(package.read(self.output), {'existing': True})

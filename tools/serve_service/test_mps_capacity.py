"""Contracts for opting in to a verified MPS connection at engine startup."""
import copy
from pathlib import Path
import unittest

from tools.serve_ops import contracts, fixtures
from tools.serve_recovery import profile_contract
from tools.serve_service import capacity, package, supervisor, test_capacity, test_service


class MpsCapacityTests(unittest.TestCase):
    setUp = test_capacity.CapacityTests.setUp
    fixture = test_capacity.CapacityTests.fixture
    observation = test_capacity.CapacityTests.observation
    sealed_command = test_capacity.CapacityTests.sealed_command

    def test_profile_and_arguments_across_versions_and_fallback(self):
        for version in (1, 2):
            for choice in ({}, {'require_cuda_mps': False}, {'require_cuda_mps': True}):
                selected = capacity.normalize(dict(version=version, **choice))
                pair = profile_contract.profile_pair(profile_contract.profiles(selected))
                for profile in pair.values():
                    self.assertEqual({k: profile[k] for k in choice}, choice)
                    settings = package.settings(18182, 0, capacity_profile=profile)
                    argv = package.command('/pkg', dict(model_dir='/model', settings=settings))
                    self.assertEqual(argv.count('--require-cuda-mps'),
                                     int(choice.get('require_cuda_mps', False)))
                    self.assertTrue({'True', 'False'}.isdisjoint(argv))
                if choice.get('require_cuda_mps'):
                    del pair['light']['require_cuda_mps']
                    with self.assertRaises(ValueError):
                        profile_contract.profile_pair(pair)
            for value in (0, 1, 'true', None):
                with self.subTest(version=version, value=value), self.assertRaises(RuntimeError):
                    capacity.normalize(dict(version=version, require_cuda_mps=value))

    def test_checked_configuration_and_readiness_identity(self):
        raw = fixtures.configuration(version=5)
        self.assertNotIn('require_cuda_mps', contracts.configuration(raw, version=5))
        self.assertIs(contracts.configuration(dict(raw, require_cuda_mps=True), version=5)['require_cuda_mps'], True)
        for value in (0, 1, False, 'true', None):
            with self.subTest(value=value), self.assertRaises(contracts.InvalidObservation):
                contracts.configuration(dict(raw, require_cuda_mps=value), version=5)
        self.selected = capacity.normalize(dict(version=2, require_cuda_mps=True))
        checked = self.observation()
        self.assertEqual(supervisor.classify(checked, 'protocol', 'binary', profile=self.selected), 'READY')
        qualified = profile_contract.configuration(self.selected, checked['configuration'])
        self.assertIs(qualified['require_cuda_mps'], True)
        for change in ({}, {'require_cuda_mps': False}, {'require_cuda_mps': 1}):
            bad = copy.deepcopy(checked)
            del bad['configuration']['require_cuda_mps']
            bad['configuration'].update(change)
            with self.assertRaises(supervisor.BindingMismatch):
                supervisor.classify(bad, 'protocol', 'binary', profile=self.selected)
            with self.assertRaises(ValueError):
                profile_contract.configuration(self.selected, bad['configuration'])
        legacy = dict(self.selected)
        del legacy['require_cuda_mps']
        with self.assertRaises(supervisor.BindingMismatch):
            supervisor.classify(checked, 'protocol', 'binary', profile=legacy)
        direct = test_service.Case.observation(self)
        direct['configuration']['require_cuda_mps'] = True
        with self.assertRaises(supervisor.BindingMismatch):
            supervisor.classify(direct, 'protocol', 'binary')

    def test_sealed_command_requires_observation_and_its_schema(self):
        binary, release, model = self.fixture()
        chosen = dict(version=2, require_cuda_mps=True)
        with self.assertRaisesRegex(RuntimeError, 'required CUDA MPS connection'):
            package.prepare(binary, release, model, self.root/'missing', capacity_config=chosen)
        header = package.read(release)
        declarations = Path(header['release_declarations']['directory'])
        config = declarations/'configuration.json'
        source = Path(__file__).resolve().parents[2]/'docs'
        schema = package.read(source/'serve-config-v1.schema.json')
        bundle = package.read_openapi(source/'serve-openapi-bundle-v1.json')
        component = bundle['components']['schemas']['serve-config-v1.schema.json']
        self.assertEqual(component['properties']['require_cuda_mps'], schema['properties']['require_cuda_mps'])
        self.assertNotIn('require_cuda_mps', schema['required'])
        for value in (None, 1, False, 'true'):
            package.save(config, dict(header['observed_configuration'], require_cuda_mps=value))
            with self.assertRaisesRegex(RuntimeError, 'required CUDA MPS connection'):
                package.check_cuda_declarations(declarations, chosen)
        header['observed_configuration']['require_cuda_mps'] = True
        package.save(config, header['observed_configuration'])
        header['release_declarations']['files']['configuration.json'] = package.sha(config)
        package.save(release, header)
        with self.assertRaisesRegex(RuntimeError, 'schema omits the CUDA MPS'):
            package.prepare(binary, release, model, self.root/'stale-schema', capacity_config=chosen)
        sealed_schema = declarations/'schemas/config.json'
        for value in (True, {'const': 1, 'type': 'boolean'}, {'const': True, 'type': 'integer'}):
            package.save(sealed_schema, {'properties': {'require_cuda_mps': value}})
            with self.assertRaisesRegex(RuntimeError, 'schema omits the CUDA MPS'):
                package.check_cuda_declarations(declarations, chosen)
        package.save(sealed_schema, schema)
        header['chat_protocol']['config_schema_sha256'] = package.sha(sealed_schema)
        header['release_declarations']['files']['schemas/config.json'] = package.sha(sealed_schema)
        package.save(release, header)
        receipt = package.prepare(binary, release, model, self.root/'selected', capacity_config=chosen)
        argv = self.sealed_command(receipt)
        self.assertEqual(argv.count('--require-cuda-mps'), 1)
        self.assertNotIn('True', argv)

"""Contracts for opting in to a verified MPS connection at engine startup."""
import copy
import os
import subprocess
from pathlib import Path
import unittest
from unittest import mock

from tools.serve_ops import contracts, fixtures
from tools.serve_recovery import profile_contract
from tools.serve_service import capacity, owned_mps, package, supervisor, test_capacity, test_service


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

    def test_private_mps_normalization_observation_and_recovery_pair(self):
        key = 'owned_cuda_mps_limit_mib'
        for version in (1, 2):
            for bad in (True, False, 0, -1, 1048577, None, '1536', 1.5):
                with self.subTest(bad=bad), self.assertRaises(RuntimeError):
                    capacity.normalize({'version': version, key: bad})
            with self.assertRaises(RuntimeError):
                capacity.normalize({'version': version, key: 1536, 'require_cuda_mps': False})
            self.selected = capacity.normalize({'version': version, key: 1536})
            pair = profile_contract.profiles(self.selected)
            for selected in profile_contract.profile_pair(pair).values():
                self.assertIs(selected['require_cuda_mps'], True)
                self.assertEqual(selected[key], 1536)
            pair['light'][key] = 1024
            with self.assertRaises(ValueError):
                profile_contract.profile_pair(pair)
            observed = self.observation()
            self.assertEqual(profile_contract.configuration(self.selected, observed['configuration'])[key], 1536)
            for bad in (None, 512, True, '1536'):
                observed['configuration'][key] = bad
                with self.assertRaises(supervisor.BindingMismatch):
                    supervisor.classify(observed, 'protocol', 'binary', profile=self.selected)
            del observed['configuration'][key]
            with self.assertRaises(supervisor.BindingMismatch):
                supervisor.classify(observed, 'protocol', 'binary', profile=self.selected)

    def test_private_mps_raw_configuration_and_driver_replies(self):
        key = 'owned_cuda_mps_limit_mib'
        raw = fixtures.configuration(version=5)
        with self.assertRaises(contracts.InvalidObservation):
            contracts.configuration(dict(raw, **{key: 512}), version=5)
        raw['require_cuda_mps'] = True
        for bad in (0, -1, '1', False, 1048577):
            with self.assertRaises(contracts.InvalidObservation):
                contracts.configuration(dict(raw, **{key: bad}), version=5)
        self.assertEqual(contracts.configuration(dict(raw, **{key: 512}), version=5)[key], 512)
        for limit, reply in ((512, '512M'), (98304, '96G'), (1536, '1536M'),
                             (1025, '1G'), (1536, '1G'), (2047, '1G')):
            self.assertTrue(owned_mps.confirms_limit(reply, limit))
        for reply in ('', 'UNLIMITED', '1', '2G', '0G', '1535M', '512M\n1M'):
            self.assertFalse(owned_mps.confirms_limit(reply, 1536))

    def test_private_mps_sealed_runtime_and_old_engine_refusal(self):
        binary, release, model = self.fixture()
        key = 'owned_cuda_mps_limit_mib'
        chosen = {'version': 2, key: 1536}
        header = package.read(release)
        decl = Path(header['release_declarations']['directory'])
        schema = package.read(package.ROOT/'docs/serve-config-v1.schema.json')
        bundle = package.read_openapi(package.ROOT/'docs/serve-openapi-bundle-v1.json')
        self.assertEqual(schema['properties'][key],
                         bundle['components']['schemas']['serve-config-v1.schema.json']['properties'][key])
        header['observed_configuration'].update(require_cuda_mps=True)
        package.save(decl/'configuration.json', header['observed_configuration'])
        package.save(decl/'schemas/config.json', schema)
        for wrong in (None, 0, 512, '1536', True):
            observed = dict(header['observed_configuration'], **{key: wrong})
            package.save(decl/'configuration.json', observed)
            with self.assertRaisesRegex(RuntimeError, 'selected private CUDA MPS limit'):
                package.check_cuda_declarations(decl, capacity.normalize(chosen))
        header['observed_configuration'][key] = 1536
        package.save(decl/'configuration.json', header['observed_configuration'])
        broken = copy.deepcopy(schema)
        del broken['properties'][key]
        package.save(decl/'schemas/config.json', broken)
        with self.assertRaisesRegex(RuntimeError, 'schema omits the private CUDA MPS limit'):
            package.check_cuda_declarations(decl, capacity.normalize(chosen))
        package.save(decl/'schemas/config.json', schema)
        header['chat_protocol']['config_schema_sha256'] = package.sha(decl/'schemas/config.json')
        for name in ('configuration.json', 'schemas/config.json'):
            header['release_declarations']['files'][name] = package.sha(decl/name)
        package.save(release, header)
        receipt = package.prepare(binary, release, model, self.root/'owned', capacity_config=chosen)
        command = self.sealed_command(receipt)
        self.assertEqual(Path(command[2]), Path(receipt['package'])/'source'/package.OWNED_MPS_LAUNCHER)
        self.assertEqual(owned_mps.selected_limit(command[4:]), 1536)
        env = {k: v for k, v in os.environ.items() if not k.startswith(('Q4T_', 'CUDA_'))}
        failed = subprocess.run(command, env=env, capture_output=True, text=True, timeout=5)
        self.assertNotEqual(failed.returncode, 0)
        self.assertIn('requires an inherited exclusive GPU lease', failed.stderr)
        self.assertNotIn('ModuleNotFoundError', failed.stderr)
        launcher = Path(command[2])
        launcher.chmod(0o600)
        launcher.write_bytes(launcher.read_bytes()+b'# changed\n')
        with self.assertRaises(RuntimeError):
            package.verify(receipt['package'], receipt['manifest_sha256'])

    def test_subsequent_client_limit_is_optional_and_bound_to_model_capacity(self):
        key = 'owned_cuda_mps_next_client_limit_mib'
        model = 'owned_cuda_mps_limit_mib'
        for v in (1, 2):
            for bad in (0, -1, 513, True, '256'):
                with self.subTest(value=bad), self.assertRaises(RuntimeError):
                    capacity.normalize({'version': v, model: 512, key: bad})
            with self.assertRaises(RuntimeError):
                capacity.normalize({'version': v, key: 1})
            self.selected = capacity.normalize({'version': v, model: 512, key: 1})
            pair = profile_contract.profiles(self.selected)
            self.assertTrue(all(p[key] == 1 for p in profile_contract.profile_pair(pair).values()))
            pair['light'][key] = 2
            with self.assertRaises(ValueError):
                profile_contract.profile_pair(pair)
            checked = self.observation()
            self.assertEqual(profile_contract.configuration(self.selected, checked['configuration'])[key], 1)
            plain = dict(self.selected)
            del plain[key]
            with self.assertRaises(supervisor.BindingMismatch):
                supervisor.classify(checked, 'protocol', 'binary', profile=plain)
            for bad in (None, 2, True):
                changed = copy.deepcopy(checked)
                changed['configuration'][key] = bad
                with self.assertRaises(supervisor.BindingMismatch):
                    supervisor.classify(changed, 'protocol', 'binary', profile=self.selected)
            del checked['configuration'][key]
            with self.assertRaises(supervisor.BindingMismatch):
                supervisor.classify(checked, 'protocol', 'binary', profile=self.selected)
        config = fixtures.configuration(version=5)
        config.update(require_cuda_mps=True)
        with self.assertRaises(contracts.InvalidObservation):
            contracts.configuration(dict(config, **{key: 1}), version=5)
        config[model] = 512
        for bad in (0, True, 513, '1'):
            with self.assertRaises(contracts.InvalidObservation):
                contracts.configuration(dict(config, **{key: bad}), version=5)
        for value in (1, 512):
            observed = contracts.configuration(dict(config, **{key: value}), version=5)
            self.assertEqual(observed[key], value)

    def test_subsequent_limit_requires_exact_sealed_configuration_and_schema(self):
        binary, release, model = self.fixture()
        key = 'owned_cuda_mps_next_client_limit_mib'
        selected = dict(version=2, owned_cuda_mps_limit_mib=512, owned_cuda_mps_next_client_limit_mib=1)
        profile = capacity.normalize(selected)
        header = package.read(release)
        declarations = Path(header['release_declarations']['directory'])
        schema = package.read(package.ROOT/'docs/serve-config-v1.schema.json')
        bundle = package.read_openapi(package.ROOT/'docs/serve-openapi-bundle-v1.json')
        self.assertEqual(bundle['components']['schemas']['serve-config-v1.schema.json']['properties'][key],
                         schema['properties'][key])
        public = header['observed_configuration']
        public.update(require_cuda_mps=True, owned_cuda_mps_limit_mib=512)
        package.save(declarations/'schemas/config.json', schema)
        for bad in ({}, {key: 64}, {key: True}):
            package.save(declarations/'configuration.json', public | bad)
            with self.assertRaisesRegex(RuntimeError, 'selected private CUDA MPS limit'):
                package.check_cuda_declarations(declarations, profile)
        public[key] = 1
        package.save(declarations/'configuration.json', public)
        missing = copy.deepcopy(schema)
        del missing['properties'][key]
        package.save(declarations/'schemas/config.json', missing)
        with self.assertRaisesRegex(RuntimeError, 'schema omits the private CUDA MPS limit'):
            package.check_cuda_declarations(declarations, profile)
        missing = copy.deepcopy(schema)
        del missing['dependentRequired'][key]
        package.save(declarations/'schemas/config.json', missing)
        with self.assertRaisesRegex(RuntimeError, 'limit dependencies'):
            package.check_cuda_declarations(declarations, profile)
        package.save(declarations/'schemas/config.json', schema)
        header['chat_protocol']['config_schema_sha256'] = package.sha(declarations/'schemas/config.json')
        for name in ('configuration.json', 'schemas/config.json'):
            header['release_declarations']['files'][name] = package.sha(declarations/name)
        package.save(release, header)
        receipt = package.prepare(binary, release, model, self.root/'later', capacity_config=selected)
        command = self.sealed_command(receipt)[4:]
        self.assertEqual(owned_mps.selected_limit(command), 512)
        self.assertEqual(owned_mps.selected_limit(command, owned_mps.NEXT_OPTION), 1)

    def test_later_admission_refuses_unconfirmed_limits_and_changed_membership(self):
        expected = ['', '1M', '', '1M', '99', '42']
        for index, reply in ((0, 'error'), (1, ''), (2, 'error'), (3, '512M'),
                             (4, '100'), (5, '42\n43')):
            answers = expected.copy()
            answers[index] = reply
            with self.subTest(step=index), mock.patch.object(owned_mps, 'admin', side_effect=answers), self.assertRaises(ValueError):
                owned_mps.limit_later_clients({}, '99', 42, 1)
        with mock.patch.object(owned_mps, 'admin', side_effect=expected) as driver:
            owned_mps.limit_later_clients({}, '99', 42, 1)
            self.assertEqual([c.args[1] for c in driver.call_args_list], [
                'set_default_device_pinned_mem_limit 0 1M', 'get_default_device_pinned_mem_limit 0',
                'set_device_pinned_mem_limit 99 0 1M', 'get_device_pinned_mem_limit 99 0',
                'get_server_list', 'get_client_list 99'])

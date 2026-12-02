"""Managed CUDA pool capacity, observation, sealed argv and fallback contracts."""
import copy
import unittest
from pathlib import Path

from tools.serve_ops import contracts, fixtures
from tools.serve_recovery import profile_contract
from tools.serve_service import capacity, package, supervisor, test_capacity


def capability():
    return dict(profile='q4t-linked-cuda-async-pool-v1', scope='linked_cudaMallocAsync',
                device_default_changed=False, graph_capture='reject_when_capped',
                whole_server_ram_limit=False)


def observation(limit):
    return dict(profile='q4t-linked-cuda-async-pool-v1', requested_mib=limit,
                effective_limit_bytes=limit << 20, source='cli', whole_server_ram_limit=False)


class AsyncPoolCapacityTests(unittest.TestCase):
    setUp = test_capacity.CapacityTests.setUp
    fixture = test_capacity.CapacityTests.fixture
    sealed_command = test_capacity.CapacityTests.sealed_command

    def test_normalized_and_fallback_identity(self):
        for version in (1, 2):
            self.assertNotIn('cuda_async_pool_limit_mib', capacity.normalize(dict(version=version)))
            for value in (True, 1.0, -1, 1048577, None):
                with self.subTest(value=value), self.assertRaises(RuntimeError):
                    capacity.normalize(dict(version=version, cuda_async_pool_limit_mib=value))
            for limit in (0, 32, 1048576):
                profile = capacity.normalize(dict(version=version, cuda_async_pool_limit_mib=limit))
                pair = profile_contract.profiles(profile)
                self.assertEqual(profile_contract.profile_pair(pair)['light']['cuda_async_pool_limit_mib'], limit)
                del pair['light']['cuda_async_pool_limit_mib']
                with self.assertRaises(ValueError):
                    profile_contract.profile_pair(pair)

    def test_raw_and_flattened_observations_bind_the_effective_maximum(self):
        raw = fixtures.configuration(version=5)
        self.assertNotIn('cuda_async_pool_limit_mib', contracts.configuration(raw, version=5))
        selected = capacity.normalize(dict(version=1, cuda_async_pool_limit_mib=32))
        expected = dict(supervisor.expected_configuration(selected),
                        default_output_tokens=selected['max_tokens'],
                        request_deadline_ms=selected['request_deadline_ms'], mtp_k=3,
                        startup_memory_headroom_mib=selected['startup_memory_headroom_mib'])
        actual = contracts.configuration(dict(raw, cuda_async_pool=observation(32)), version=5)
        self.assertEqual(actual['cuda_async_pool_limit_mib'], 32)
        capacity.observation(selected, expected)
        for changes in (dict(effective_limit_bytes=(32 << 20) + 1), dict(requested_mib=True),
                        dict(requested_mib=1048577), dict(effective_limit_bytes=False),
                        dict(whole_server_ram_limit=0), dict(profile='other'), dict(source='other')):
            with self.subTest(changes=changes), self.assertRaises(contracts.InvalidObservation):
                contracts.configuration(dict(raw, cuda_async_pool=observation(32) | changes), version=5)
        legacy = capacity.normalize(dict(version=1))
        with self.assertRaises(RuntimeError):
            capacity.observation(legacy, expected)
        del expected['cuda_async_pool_limit_mib']
        with self.assertRaises(RuntimeError):
            capacity.observation(selected, expected)
        capacity.observation(legacy, expected)
        capacity.observation(legacy, dict(expected, cuda_async_pool_limit_mib=0))

    def test_old_release_and_tampered_sealed_profile_cannot_enable_new_option(self):
        binary, release, model = self.fixture()
        for limit in (0, 32):
            with self.assertRaisesRegex(RuntimeError, 'declare the linked CUDA async pool'):
                package.prepare(binary, release, model, self.root/'refused',
                                capacity_config=dict(version=1, cuda_async_pool_limit_mib=limit))
        receipt = package.prepare(binary, release, model, self.root/'legacy',
                                  capacity_config=dict(version=1))
        self.assertNotIn('--cuda-async-pool-limit-mib', self.sealed_command(receipt))
        target = Path(receipt['package'])
        manifest = package.read(target/'manifest.json')
        manifest['settings']['profile']['cuda_async_pool_limit_mib'] = 16
        package.save(target/'manifest.json', manifest)
        with self.assertRaisesRegex(RuntimeError, 'declare the linked CUDA async pool'):
            package.verify(target, package.sha(target/'manifest.json'))

    def test_sealed_package_uses_actual_capability_and_retains_explicit_option(self):
        binary, release, model = self.fixture()
        header = package.read(release)
        directory = Path(header['release_declarations']['directory'])
        for name, pool in [('capabilities.json', capability()), ('configuration.json', observation(0))]:
            value = package.read(directory/name)
            value['cuda_async_pool'] = pool
            package.save(directory/name, value)
            header['release_declarations']['files'][name] = package.sha(directory/name)
            if name == 'configuration.json':
                header['observed_configuration'] = value
        package.save(release, header)
        with self.assertRaisesRegex(RuntimeError, 'schema omits the CUDA async pool'):
            package.prepare(binary, release, model, self.root/'stale-schema',
                            capacity_config=dict(version=2, cuda_async_pool_limit_mib=32))
        root = Path(__file__).resolve().parents[2]
        schema = package.read(root/'docs/serve-config-v1.schema.json')
        bundled = package.read_openapi(root/'docs/serve-openapi-bundle-v1.json')
        component = bundled['components']['schemas']['serve-config-v1.schema.json']
        self.assertEqual(component['properties']['cuda_async_pool'], schema['properties']['cuda_async_pool'])
        config_schema = directory/'schemas/config.json'
        package.save(config_schema, schema)
        digest = package.sha(config_schema)
        header['release_declarations']['files']['schemas/config.json'] = digest
        header['chat_protocol']['config_schema_sha256'] = digest
        package.save(release, header)
        for limit in (0, 32):
            receipt = package.prepare(binary, release, model, self.root/str(limit),
                capacity_config=dict(version=2, cuda_async_pool_limit_mib=limit))
            argv = self.sealed_command(receipt)
            self.assertEqual(argv.count('--cuda-async-pool-limit-mib'), 1)
            self.assertEqual(argv[argv.index('--cuda-async-pool-limit-mib') + 1], str(limit))
        for key, value in capability().items():
            bad = copy.deepcopy(capability())
            bad[key] = int(value) if type(value) is bool else 'other'
            self.assertFalse(package.supports_async_pool(dict(cuda_async_pool=bad)))

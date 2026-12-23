"""Managed linked CUDA allocation quotas across CLI, sealing, and recovery."""
import copy
from pathlib import Path
import unittest

from tools.serve_ops import contracts, fixtures
from tools.serve_recovery import profile_contract
from tools.serve_service import capacity, package, supervisor, test_capacity, test_service

KEY = 'cuda_allocation_limit_mib'
FLAG = '--cuda-allocation-limit-mib'
FIELD = 'cuda_allocation_quota'
DOCS = Path(__file__).resolve().parents[2] / 'docs'
REAL = DOCS / 'evidence/serve-native-embedding-business-20261111'


class AllocationQuotaTests(unittest.TestCase):
    setUp = test_capacity.CapacityTests.setUp
    fixture = test_capacity.CapacityTests.fixture
    observation = test_capacity.CapacityTests.observation
    sealed_command = test_capacity.CapacityTests.sealed_command

    def test_profiles_preserve_auto_zero_positive_and_omission(self):
        for version in (1, 2):
            self.assertNotIn(KEY, capacity.normalize(dict(version=version)))
            for value in (False, 1.0, -1, 1048577, '32', None, [], {}):
                with self.subTest(value=value), self.assertRaises(RuntimeError):
                    capacity.normalize({'version': version, KEY: value})
            for limit in ('auto', 0, 32, 1048576):
                selected = capacity.normalize({'version': version, KEY: limit})
                pair = profile_contract.profile_pair(profile_contract.profiles(selected))
                for profile in pair.values():
                    args = package.command('/pkg', dict(model_dir='/model', settings=
                                           package.settings(8012, 0, capacity_profile=profile)))
                    self.assertEqual(args.count(FLAG), 1)
                    self.assertEqual(args[args.index(FLAG) + 1], str(limit))
                del pair['light'][KEY]
                with self.assertRaises(ValueError):
                    profile_contract.profile_pair(pair)

    def test_native_report_validates_effective_bytes_resolution_and_scope(self):
        raw = fixtures.configuration(version=5)
        self.assertNotIn(KEY, contracts.configuration(raw, version=5))
        auto = package.read(REAL/'config-1.json')[FIELD]
        cases = [auto, dict(auto, source='cli')]
        for limit in (0, 32, 1048576):
            cases.append(dict(auto, requested_mib=limit, effective_limit_bytes=limit << 20,
                              source='cli', enabled=bool(limit),
                              resolution='requested_mib' if limit else 'explicitly_disabled'))
        for row in cases:
            cfg = contracts.configuration(dict(raw, **{FIELD: row}), version=5)
            self.assertEqual(cfg[KEY], row['requested_mib'])
        invalid = [dict(row, enabled=not row['enabled']) for row in cases]
        invalid.extend(dict(cases[-1], **change) for change in (
            dict(requested_mib=True), dict(requested_mib='2'), dict(requested_mib=1048577),
            dict(effective_limit_bytes=(1048576 << 20) - 1), dict(source='builtin_default'),
            dict(scope='gpu'), dict(physical_ram_limit=0), dict(external_library_calls_covered=True),
            dict(no_budget_bypasses_quota=0), dict(profile='old'), dict(enabled=1),
            dict(resolution='explicitly_disabled')))
        invalid.extend([None, dict(auto, effective_limit_bytes=0), dict(auto, source='unknown'),
                        dict(auto, effective_limit_bytes=True), dict(auto, resolution='requested_mib')])
        for row in invalid:
            with self.subTest(report=row), self.assertRaises(contracts.InvalidObservation):
                contracts.configuration(dict(raw, **{FIELD: row}), version=5)

    def test_supervisor_and_recovery_check_the_effective_configuration(self):
        for limit in ('auto', 0, 32):
            self.selected = capacity.normalize({'version': 2, KEY: limit})
            probe = self.observation()
            supervisor.classify(probe, 'protocol', 'binary', profile=self.selected)
            profile_contract.configuration(self.selected, probe['configuration'])
            for observed in (None, False, '0', 31):
                bad = copy.deepcopy(probe)
                if observed is None:
                    del bad['configuration'][KEY]
                else:
                    bad['configuration'][KEY] = observed
                with self.subTest(observed=observed), self.assertRaises(supervisor.BindingMismatch):
                    supervisor.classify(bad, 'protocol', 'binary', profile=self.selected)
        self.selected = capacity.normalize(dict(version=2))
        for direct in (False, True):
            probe = test_service.Case.observation(self) if direct else self.observation()
            profile = None if direct else self.selected
            supervisor.classify(probe, 'protocol', 'binary', profile=profile)
            probe['configuration'][KEY] = 'auto'
            supervisor.classify(probe, 'protocol', 'binary', profile=profile)
            for limit in (0, 32):
                probe['configuration'][KEY] = limit
                with self.assertRaises(supervisor.BindingMismatch):
                    supervisor.classify(probe, 'protocol', 'binary', profile=profile)

    def test_sealed_package_requires_qualified_declarations_for_opt_in(self):
        binary, release, model = self.fixture()
        selected = {'version': 2, KEY: 32}
        with self.assertRaisesRegex(RuntimeError, 'declare the linked CUDA allocation quota'):
            package.prepare(binary, release, model, self.root/'missing', capacity_config=selected)
        old = package.prepare(binary, release, model, self.root/'old', capacity_config=dict(version=2))
        self.assertNotIn(FLAG, self.sealed_command(old))
        target = Path(old['package'])
        manifest = package.read(target/'manifest.json')
        manifest['settings']['profile'][KEY] = 32
        package.save(target/'manifest.json', manifest)
        with self.assertRaisesRegex(RuntimeError, 'declare the linked CUDA allocation quota'):
            package.verify(target, package.sha(target/'manifest.json'))

        header = package.read(release)
        declarations = Path(header['release_declarations']['directory'])
        def put(name, value):
            package.save(declarations/name, value)
            header['release_declarations']['files'][name] = package.sha(declarations/name)
        for name, source in [('capabilities.json', 'capabilities-1.json'), ('configuration.json', 'config-1.json')]:
            value = package.read(declarations/name)
            value[FIELD] = package.read(REAL/source)[FIELD]
            put(name, value)
            if name == 'configuration.json':
                header['observed_configuration'] = value
        package.save(release, header)
        with self.assertRaisesRegex(RuntimeError, 'schema omits the CUDA allocation quota'):
            package.prepare(binary, release, model, self.root/'missing-schema', capacity_config=selected)
        schema = package.read(DOCS/'serve-config-v1.schema.json')
        stale = copy.deepcopy(schema)
        stale['properties'][FIELD]['properties']['requested_mib']['oneOf'][1]['maximum'] = 16
        put('schemas/config.json', stale)
        with self.assertRaisesRegex(RuntimeError, 'schema omits the CUDA allocation quota'):
            package.check_cuda_declarations(declarations, capacity.normalize(selected))
        put('schemas/config.json', schema)
        header['chat_protocol']['config_schema_sha256'] = header['release_declarations']['files']['schemas/config.json']
        package.save(release, header)
        for limit in ('auto', 0, 32):
            receipt = package.prepare(binary, release, model, self.root/str(limit),
                                      capacity_config={'version': 2, KEY: limit})
            argv = self.sealed_command(receipt)
            self.assertEqual(argv.count(FLAG), 1)
            self.assertEqual(argv[argv.index(FLAG) + 1], str(limit))

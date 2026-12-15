"""Verify the observed handoff failures, guarded entries and process cleanup."""
import json
from pathlib import Path
import re

HERE = Path(__file__).resolve().parent
PREVIOUS = HERE.parent / 'serve-host-runtime-admission-20261215'


def read(name):
    return json.loads((HERE / name).read_bytes())


def log(name):
    return (HERE / (name + '.log')).read_text()


def passed(name, count):
    text = log(name)
    assert re.search(rf'^Ran {count} tests in .*\n\s*OK\s*\Z', text, re.M)
    cases = re.findall(r'^test_\w+ \(([^)]+)\) .*? ok$', text, re.M)
    assert len(set(cases)) == len(cases) == count
    return set(cases)


def main():
    thor = read('thor.json')
    assert thor['arch'] == 'aarch64' and 'Thor' in thor['model']
    assert thor['registered_revision'] == 786 and thor['desired'] == 'STOPPED'
    assert not any(thor[k] for k in ('temporary_resources_remaining', 'temporary_installs_remaining',
                                    'model_starts', 'systemd_units_installed', 'global_gpu_filter',
                                    'host_reboot', 'active_roles'))
    assert thor['fixture_guardian'] == read(PREVIOUS / 'guardian.json')['candidate']
    prior = read(PREVIOUS / 'thor.json')
    inputs = read('change-validation.json')['inputs']
    source = read(PREVIOUS / 'change-validation.json')['inputs']
    for role in ('primary', 'fallback'):
        installed = thor['installed'][role]
        assert installed['manifest'] == prior['installed'][role]['manifest']
        for name in ('host_entry', 'host_install'):
            path = 'tools/serve_recovery/' + name + '.py'
            assert installed['source'][path] == prior['installed'][role]['source'][path]
            assert thor['previous_sources'][path] == source[path]
            assert len({inputs[path], source[path], installed['source'][path]}) == 3
    assert "AssertionError: 'RUNNING' is not None" in log('before')
    assert 'TimeoutExpired' in log('before') and 'FAILED (failures=1, errors=1)' in log('before')
    assert log('prior').count("AssertionError: 'RUNNING' is not None") == 2
    assert 'FAILED (failures=2)' in log('prior')
    assert "'recovery file identity changed' not found" in log('neighbors')
    runtime = passed('runtime', 31)
    pins = passed('policy', 5)
    assert pins <= runtime and all('test_outer_rearm_' in test for test in pins)
    assert sum('.RuntimeAdmissionTests.' in test for test in runtime) == 19
    assert any('test_mutable_package_tamper' in test for test in runtime)
    controls = passed('controls', 7)
    assert sum('.PolicyPinTests.' in test for test in controls) == 2
    adoption = log('adoption')
    installed = set(re.findall(r'^test_\w+ \(([^)]+)\) .*? ok$', adoption, re.M))
    failed, = re.findall(r'^test_\w+ \(([^)]+)\) .*? ERROR$', adoption, re.M)
    assert len(installed) == 21 and 'resource installation selection changed' in adoption
    assert any('test_ensure_adopts_live_native_core_after_outer_death_without_model_restart' in test
               for test in installed)
    identity = passed('identity', 3)
    assert failed in identity and sum('test_cli_init_status_and_repeat' in test for test in identity) == 2
    all_cases = runtime | controls | installed | identity
    assert len(all_cases) == 62 and len({x.rsplit('.', 1)[1] for x in all_cases}) == 60
    audit = read('inventory.json')
    assert audit['inventory_current'] and not audit['errors'] and audit['mutation_checks'] == 41
    print('Thor policy handoff, 19 interleavings, adoption and resource identity. 60 distinct test names.')


if __name__ == '__main__':
    main()

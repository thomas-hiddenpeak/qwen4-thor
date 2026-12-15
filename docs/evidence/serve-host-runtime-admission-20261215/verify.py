"""Reconcile captured Thor host cases offline. No root or GPU access."""
import ast
import hashlib
import json
from pathlib import Path
import re

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]


def read(name):
    return json.loads((HERE / name).read_bytes())


def cases(name, total, result):
    text = (HERE / (name + '.log')).read_text()
    rows = re.findall(r'^test_\w+ \(([\w.]+)\) \.\.\. (ok|FAIL|ERROR)$', text, re.M)
    assert len(rows) == len(dict(rows)) == total
    assert re.search(rf'^Ran {total} tests in [\d.]+s$', text, re.M)
    assert text.strip().endswith(result)
    return {label: {test for test, actual in rows if actual == label}
            for label in ('ok', 'FAIL', 'ERROR')}, text


device = read('thor.json')
assert device['arch'] == 'aarch64' and 'Thor' in device['model']
assert not device['host_reboot'] and not device['global_gpu_filter']
for key in ('model_starts', 'systemd_units_installed', 'temporary_resources_remaining',
            'temporary_installs_remaining'):
    assert device[key] == 0
issued = '../serve-reader-provider-release-20261215/'
published = read(issued + 'issued.json')['publication']
packages = read(issued + 'registration/packages.json')
assert device['registered_revision'] == published['publication_revision'] == 786
assert published['desired'] == 'STOPPED'
assert published['primary'] != published['fallback']
names = ('host_entry', 'host_install', 'host_systemd', 'outer_runtime', 'outer_daemon')
for role in ('primary', 'fallback'):
    package = device['installed'][role]
    assert package['manifest'] == published[role] == packages[role]['manifest_sha256']
    assert package['source'] == device['installed']['primary']['source']
    assert set(package['source']) == {'tools/serve_recovery/' + n + '.py' for n in names}
    for path, old in package['source'].items():
        assert re.fullmatch('[0-9a-f]{64}', old)
        assert hashlib.sha256((ROOT / path).read_bytes()).hexdigest() != old

original, trace = cases('before', 7, 'FAILED (failures=6)')
interim, more = cases('second-boundary', 3, 'FAILED (failures=2)')
assert trace.count("AssertionError: 'RUNNING' is not None") == 6
assert more.count("AssertionError: 'RUNNING' is not None") == 2
assert len(original['FAIL'] | interim['FAIL']) == 8
final, _ = cases('runtime', 24, 'OK')
transfer, _ = cases('handoff', 2, 'OK')
passed = final['ok']
assert len(passed) == 24 and len(transfer['ok']) == 2
assert original['FAIL'] | interim['FAIL'] | original['ok'] | interim['ok'] <= passed
suite = 'RuntimeAdmissionTests'
tree = ast.parse((ROOT / 'tools/serve_recovery/test_host_install.py').read_bytes())
tests = next(node for node in tree.body if isinstance(node, ast.ClassDef) and node.name == suite)
expected = {'tools.serve_recovery.test_host_install.' + suite + '.' + node.name
            for node in tests.body if isinstance(node, ast.FunctionDef) and node.name.startswith('test_')}
assert len(expected) == 14 and expected <= passed
assert len([t for t in passed if '.AdapterTests.' in t]) == 5
assert len([t for t in passed if '.HostTests.' in t]) == 5
support, output = cases('controls', 23, 'FAILED (errors=8)')
retry, _ = cases('reboot', 8, 'OK')
assert output.count('PermissionError: [Errno 13]') == 8
assert len(support['ok']) == 15 and retry['ok'] == support['ERROR']
assert all('.test_outer_reboot.' in t for t in retry['ok'])
assert len(passed | transfer['ok'] | support['ok'] | retry['ok']) == 49
inventory = read('inventory.json')
assert inventory['inventory_current'] and not inventory['errors'] and inventory['mutation_checks'] == 41
print('49 distinct CPU cases, including 14 runtime interleavings. rev786 pair unchanged.')

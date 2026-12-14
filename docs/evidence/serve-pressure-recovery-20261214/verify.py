"""Verify retained traces and replay only the decision. No cgroup or model is created."""
import gzip
from hashlib import sha256
import json
from pathlib import Path
import re
import subprocess
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
ISSUED = HERE.parent / 'serve-inference-contract-release-20261214'
sys.path.insert(0, str(ROOT))
from tools.serve_recovery import resource_client, resource_compat


def read(name):
    return json.loads((HERE / name).read_bytes())


def rerun(name, *args):
    raw = subprocess.check_output([sys.executable, '-IB', HERE / name, *args], cwd=ROOT, timeout=20)
    return json.loads(raw)


def check_host():
    trace = read('kernel.json')
    assert trace['arch'] == 'aarch64' and 'Thor' in trace['model']
    assert trace['model_starts'] == trace['gpu_actions'] == 0 and trace['removed'] is True
    limit = trace['limit']
    assert limit['only_test_process'] and limit['uid'] > 0 and limit['pid'] > 1
    rows = trace['samples']
    assert len(rows) == 65
    stamps = [r['sampled_monotonic_ns'] for r in rows]
    assert all(0 < b - a <= resource_client.MAX_AGE for a, b in zip(stamps, stamps[1:]))
    assert stamps[30] < limit['sample']['sampled_monotonic_ns'] < stamps[31]
    for row in [*rows, limit['sample']]:
        resource_client.validate(row)
        assert row['binding_sha256'] == rows[0]['binding_sha256']
        assert row['high_bytes'] == row['max_bytes'] == 64 * 1024**2
        assert row['memcg']['memory.current'] < row['high_bytes']
        assert row['memcg']['memory.swap.current'] == 0
        assert row['memory_events']['high'] == 0 and not row['physical_ram_limit']
    assert rows[30]['memory_events'] == limit['sample']['memory_events']
    for key in ('max', 'oom', 'oom_kill', 'oom_group_kill'):
        assert rows[31]['memory_events'][key] > rows[30]['memory_events'][key]
    assert all(row['memory_events'] == rows[31]['memory_events'] for row in rows[31:])
    assert stamps[30] - stamps[1] < 30 * 10**9 <= stamps[31] - stamps[1]
    assert stamps[62] - stamps[32] < 30 * 10**9 <= stamps[63] - stamps[32]
    return stamps


def check_packages(stamps):
    binding = read('bindings.json')
    release = json.loads((ISSUED / 'issued.json').read_bytes())['publication']
    packages = json.loads((ISSUED / 'registration/packages.json').read_bytes())
    assert release['publication_revision'] == 782
    readings = read('replay.json')
    assert [r['role'] for r in readings] == ['primary', 'fallback', 'candidate']
    assert [r['first_proposal'] for r in readings] == [31, 31, 63]
    for row in readings:
        assert row['clear'] and row['monotonic_ns'] == stamps[row['first_proposal']]
        assert set(row['readers']) == {'tools/serve_recovery/' + n + '.py'
                                      for n in ('resource_client', 'profile_controller', 'profile_memory')}
    for row in readings[:2]:
        role = row['role']
        observed = binding['registered'][role]
        assert observed['adapter_recognized'] and observed['reader'] == resource_compat.HIGH_ONLY_SHA256
        raw = gzip.decompress((HERE / f'{role}-manifest.json.gz').read_bytes())
        assert sha256(raw).hexdigest() == packages[role]['manifest_sha256'] == row['manifest'] == observed['package']
        files = json.loads(raw)['files']
        assert all(files['source/' + name] == digest for name, digest in row['readers'].items())
        assert row['readers']['tools/serve_recovery/resource_client.py'] == observed['reader']
    for name, digest in binding['candidate'].items():
        assert sha256((ROOT / 'tools/serve_recovery' / name).read_bytes()).hexdigest() == digest
    assert rerun('compare.py', 'candidate', HERE / 'kernel.json') == readings[-1]
    assert read('original.json') == dict(control=31, cached_at_31=31, high=62, max=31, oom=31, oom_kill=31)
    assert rerun('reproduction.py') == read('candidate.json') == dict(
        control=31, cached_at_31=32, high=62, max=62, oom=62, oom_kill=62)


def check_tests():
    first = (HERE / 'initial-pressure.log').read_text()
    assert 'retained controller requires a reviewed cold adapter' in first
    assert 'FAILED (errors=1)' in first
    passed = set(re.findall(r'^(test_\w+) .*? \.\.\. ok$', first, re.M))
    failed = set(re.findall(r'^(test_\w+) .*? \.\.\. ERROR$', first, re.M))
    assert len(passed) == 17 and failed == {'test_changed_hook_cannot_silently_receive_partial_backport'}
    for name, count in [('pressure', 7), ('host', 5), ('client', 6)]:
        log = (HERE / (name + '.log')).read_text()
        names = set(re.findall(r'^(test_\w+) .*? \.\.\. ok$', log, re.M))
        assert len(names) == count and log.rstrip().endswith('OK')
        if name == 'pressure':
            assert failed <= names
        passed |= names
    assert len(passed) == 29


if __name__ == '__main__':
    check_packages(check_host())
    check_tests()
    print('Verified 65 real samples, both registered readers, the source decision and 29 checks.')

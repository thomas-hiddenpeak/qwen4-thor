"""Check production identities, original HTTP observations and negative controls offline."""
import gzip
from hashlib import sha256
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(HERE))
from driver import exercise, load
from vectors import vectors

PARENT = HERE.parent / 'serve-compact-retained-20261220'
ENTRY = HERE.parent / 'serve-file-recovery-20261217/entry.cpp'
SRC = 'src/server/uploads.cpp'


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def verify_build():
    parent = load(PARENT / 'parent-native.json')
    current = load(HERE / 'native.json')
    old = gzip.decompress((PARENT / 'parent-sources.json.gz').read_bytes())
    assert sha256(old).hexdigest() == parent['source_manifest']
    source = json.loads(old)
    assert len(source) == parent['sources'] == current['sources'] == 1157
    before, after = source[SRC], digest(ROOT / SRC)
    assert before != after and old.count(before.encode()) == 1
    assert current['changed'] == {SRC: [before, after]}
    updated = old.replace(before.encode(), after.encode())
    assert sha256(updated).hexdigest() == current['source_manifest']
    assert current['prior'] == parent['engine'] != current['engine']
    assert current['prior_server'] == parent['server'] != current['server']
    assert current['prior_protocol'] == parent['protocol'] != current['protocol']
    assert 'CMakeFiles/q4t_server.dir/' + SRC + '.o' in current['objects']
    server = 'libq4t_server.a'
    assert current['retained'] == parent['retained'] | {
        'CMakeFiles/q4t.dir/src/main.cpp.o': current['objects']['CMakeFiles/q4t.dir/src/main.cpp.o'],
        server: current['server']}
    builds = {}
    for name in ('before', 'original', 'after', 'host', 'units'):
        build = parent if name in ('before', 'original') else current
        link = load(HERE / (name + '-link.json'))
        assert link['manifest'] == build['source_manifest'] and link['engine'] == build['engine']
        assert link['linked'][server] == build['server']
        assert all(build['retained'][k] == v for k, v in link['linked'].items())
        for key, value in link['inputs'].items():
            path = {'entry.cpp': ENTRY, 'probe.cpp': HERE / 'probe.cpp'}.get(key, ROOT / key)
            assert digest(path) == value
        builds[name] = link['binary']
    assert len(set(builds.values())) == 5
    return builds


def verify_direct():
    expected = [answer.rstrip() for _, answer in vectors()]
    prior = ['200 pending 3'] * 3 + ['200 pending 8589934592'] + ['200 pending 3'] * 4
    assert len(expected) == 16
    assert (HERE / 'before.txt').read_text().splitlines() == prior + expected[8:]
    assert (HERE / 'after.txt').read_text().splitlines() == expected
    names = (HERE / 'required.txt').read_text().splitlines()
    assert len(set(names)) == len(names) == 7
    assert 'uploads_create_checks_exact_bytes_and_expiry_before_writing_a_receipt' in names
    assert (HERE / 'units.txt').read_text().splitlines() == [
        *('[PASS] ' + name for name in names), '7 tests, 7 passed, 0 failed, 0 skipped']


def replay(events):
    def check(label, method, path, status, raw=None, key='', other=False, media='application/json'):
        *request, reply = next(events)
        assert request == [label, method, path, raw, key, other, media, status]
        return reply
    return check


def verify_tls(builds):
    lease = load(HERE / 'lease.json')
    assert lease['status'] == 'COMPLETED' and lease['child_returncode'] == 0
    assert lease['command'][2] == str((HERE / 'driver.py').relative_to(ROOT))
    nvml = lease['nvml_session']
    assert lease['lease_inherited_by_child'] and lease['compute_backend'] == 'nvml'
    assert nvml['status'] == 'OK' and nvml['worker_reaped']
    assert nvml['queries'] == nvml['completed_queries'] > 0
    data = load(HERE / 'tls.json')
    assert data['unchanged'] and data['protected'] == 13 and data['model_starts'] == 0
    assert data['ingress'] == load(HERE.parent / 'serve-batch-files-20261220/ingress.json')['binary']
    assert data['test_exit'] == 0 and data['units'] == builds['units']
    assert list(data['phases']) == ['original', 'candidate', 'reopened']
    saved = {}
    for name, count in [('original', 2), ('candidate', 31), ('reopened', 10)]:
        phase = data['phases'][name]
        assert phase['backend'] == builds['original' if name == 'original' else 'host']
        assert phase['backend_exit'] == 0 and phase['entry_exit'] in (0, -15)
        assert phase['ports_free'] and phase['peer_closed'] and phase['admissions'] >= count
        assert len(phase['events']) == count
        events = iter(phase['events'])
        exercise(name, replay(events), saved)
        assert next(events, None) is None


if __name__ == '__main__':
    if not __debug__:
        raise SystemExit('Assertions must be enabled')
    verify_direct()
    verify_tls(verify_build())
    print('Uploads: 8 rounding failures fixed, 8 controls preserved, 7 C++ tests, 43 TLS requests')

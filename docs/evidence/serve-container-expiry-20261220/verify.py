"""Offline source, link, storage and TLS checks. No device access."""
import gzip
from hashlib import sha256
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(HERE))
from business import digest, exercise, load

PARENT = HERE.parent / 'serve-upload-integers-20261220'
ENTRY = HERE.parent / 'serve-file-recovery-20261217/entry.cpp'
HEADER = 'include/q4t/server/object_store.h'


def compressed(name):
    return gzip.decompress((HERE / (name + '.json.gz')).read_bytes())


def verify_build():
    parent, current = load(PARENT / 'native.json'), json.loads(compressed('native'))
    assert current['prior'] == parent['engine'] != current['engine']
    assert current['prior_server'] == parent['server'] != current['server']
    assert current['prior_protocol'] == parent['protocol'] != current['protocol']
    original = compressed('sources')
    assert sha256(original).hexdigest() == current['source_manifest']
    sources = json.loads(original)
    assert len(sources) == parent['sources'] == current['sources'] == 1157
    assert set(current['changed']) == {HEADER, 'src/server/containers.cpp', 'src/server/object_store.cpp'}
    for name, (old, new) in current['changed'].items():
        assert sources[name] == digest(ROOT / name) == new and new != old
        assert original.count(new.encode()) == 1
        original = original.replace(new.encode(), old.encode())
        if name.endswith('.cpp'):
            assert 'CMakeFiles/q4t_server.dir/' + name + '.o' in current['objects']
    assert sha256(original).hexdigest() == parent['source_manifest']
    assert len(current['objects']) == 410
    main, server = 'CMakeFiles/q4t.dir/src/main.cpp.o', 'libq4t_server.a'
    assert current['retained'] == parent['retained'] | {
        main: current['objects'][main], server: current['server']}
    ingress = load(HERE.parent / 'serve-batch-files-20261220/ingress.json')
    assert len(ingress['objects']) == 22
    key = 'CMakeFiles/q4t_ingress.dir/src/server/http_request.cpp.o'
    deps = ingress['objects'][key]['inputs']
    assert deps[HEADER] == current['changed'][HEADER][0]
    deps[HEADER] = sources[HEADER]
    assert json.loads(compressed('ingress')) == ingress
    binaries = {'ingress': ingress['binary']}
    for tag in ('before', 'original', 'after', 'host', 'units'):
        build = parent if tag in ('before', 'original') else current
        link = load(PARENT / 'host-link.json' if tag == 'original' else HERE / (tag + '-link.json'))
        assert link['manifest'] == build['source_manifest'] and link['engine'] == build['engine']
        assert link['linked'][server] == build['server']
        assert all(build['retained'][k] == v for k, v in link['linked'].items())
        for name, value in link['inputs'].items():
            path = {'entry.cpp': ENTRY, 'probe.cpp': HERE / 'probe.cpp'}.get(name, ROOT / name)
            assert digest(path) == value
        binaries[tag] = link['binary']
    assert len(set(binaries.values())) == 6
    return binaries


def verify_direct():
    invalid = '400 0 invalid_request expires_after.minutes'
    missing = '404 0 object_not_found -'
    accepted = [f'200 2 {n} {n * 60}' for n in (20, 1, 1, 25, 43200)]
    rounded = [f'200 2 {n} {n * 60}' for n in (1, 1, 2, 2, 43200)]
    assert (HERE / 'before.txt').read_text().splitlines() == (
        rounded + accepted + [invalid] * 6 + ['400 0 invalid_object_request -'] * 2 +
        [invalid] * 2 + [missing] * 3)
    assert (HERE / 'after.txt').read_text().splitlines() == (
        [invalid] * 5 + accepted + [invalid] * 12 + [missing])
    names = (HERE / 'required.txt').read_text().splitlines()
    assert len(set(names)) == len(names) == 3
    assert 'container_creation_checks_exact_minutes_before_loading_files' in names
    assert (HERE / 'units.txt').read_text().splitlines() == [
        *('[PASS] ' + name for name in names), '3 tests, 3 passed, 0 failed, 0 skipped']


def replay(events):
    def check(label, method, path, status, raw=None, key='', other=False, media='application/json'):
        *request, reply = next(events)
        assert request == [label, method, path, raw, key, other, media, status]
        return reply
    return check


def verify_tls(builds):
    lease = load(HERE / 'lease.json')
    assert lease['status'] == 'COMPLETED' and lease['child_returncode'] == 0
    assert lease['command'][2] == str((HERE / 'business.py').relative_to(ROOT))
    nvml = lease['nvml_session']
    assert lease['lease_inherited_by_child'] and lease['compute_backend'] == 'nvml'
    assert nvml['status'] == 'OK' and nvml['worker_reaped']
    assert nvml['queries'] == nvml['completed_queries'] > 0
    data = load(HERE / 'tls.json')
    assert data['unchanged'] and data['protected'] == 13 and data['model_starts'] == 0
    assert data['ingress'] == builds['ingress']
    assert data['test_exit'] == 0 and data['units'] == builds['units']
    assert list(data['phases']) == ['original', 'candidate', 'reopened']
    saved = {}
    for name, count in [('original', 2), ('candidate', 27), ('reopened', 11)]:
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
    print('Container expiry: 23 storage comparisons, 3 C++ tests and 40 TLS requests verified')

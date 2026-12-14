"""Validate the four CPU controller runs without touching the installed service."""
import gzip
from hashlib import sha256
import json
from pathlib import Path
import platform
import re
import subprocess
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
PREVIOUS = HERE.parent / 'serve-pressure-recovery-20261214'
ISSUED = HERE.parent / 'serve-inference-contract-release-20261214'


def read(path):
    return json.loads((HERE / path).read_bytes())


def rerun(*args):
    raw = subprocess.check_output([sys.executable, '-IB', HERE / args[0], *args[1:]],
                                  cwd=ROOT, timeout=20)
    return json.loads(raw)



def verify():
    trace = HERE / 'kernel.json'
    host = read(trace)
    rows = host['samples']
    assert 'Thor' in host['model'] and host['arch'] == 'aarch64'
    assert host['model_starts'] == host['gpu_actions'] == 0 and host['removed']
    assert host['uid'] != 0 and host['limit'] == 16 and host['reaped'] == 15
    assert host['refused'] == 11
    assert len({r['binding_sha256'] for r in rows}) == 1
    assert [r['pids_events']['max'] for r in rows] == [0, 0, 1, 1]
    assert [r['memcg']['pids.current'] for r in rows] == [1, 16, 16, 1]
    assert all(x['sampled_monotonic_ns'] < y['sampled_monotonic_ns'] for x, y in zip(rows, rows[1:]))
    assert all(not any(r['memory_events'].values()) for r in rows)
    assert all(r['memcg']['memory.current'] + (10 << 20) < r['high_bytes'] for r in rows)
    binding = read(PREVIOUS / 'bindings.json')
    fixture = json.loads(gzip.decompress((HERE / 'retained.json.gz').read_bytes()))
    assert {k: sha256(v.encode()).hexdigest() for k, v in fixture.items()} == binding['retained']
    assert read(ISSUED / 'issued.json')['publication']['publication_revision'] == 782
    packages = read(ISSUED / 'registration/packages.json')
    runs = read('replay.json')
    assert [r['role'] for r in runs] == ['primary', 'fallback', 'original', 'candidate']
    assert [r['planned_at'] for r in runs] == [522, 522, 523, 643]
    for r in runs:
        assert r['indices'] == [0, 3]
        assert r['arch'] == 'aarch64' and r['cleaned']
        assert r['trace_sha256'] == sha256(trace.read_bytes()).hexdigest()
        assert r['model_starts'] == r['gpu_actions'] == 0
        assert r['prepared_at'] == 521 and r['receipt_at'] == 522
        assert r['held_polls'] == r['planned_at'] - r['receipt_at']
        assert r['intent'] == r['confirmed_id'] and r['charges'] == 2
        assert r['pending_revision'] == 4 and r['final_revision'] == 5
        assert len(r['sources']) == 10
        role = r['role']
        if role == 'original':
            expected = dict(runs[-1]['sources'])
            name = 'tools/serve_recovery/resource_client.py'
            expected[name] = binding['candidate']['resource_client.py']
            assert r['sources'] == expected and expected != runs[-1]['sources']
        elif role == 'candidate':
            for name, digest in r['sources'].items():
                assert sha256((ROOT / name).read_bytes()).hexdigest() == digest
        else:
            raw = gzip.decompress((PREVIOUS / (role + '-manifest.json.gz')).read_bytes())
            assert sha256(raw).hexdigest() == packages[role]['manifest_sha256'] == r['manifest']
            files = json.loads(raw)['files']
            assert all(files['source/' + n] == h for n, h in r['sources'].items())
    # A fresh service on the CI host gets new identifiers and a journal hash.
    again = rerun('handoff.py', 'candidate')
    assert again.pop('arch') == platform.machine()
    assert runs[-1].pop('arch') == host['arch']
    assert again['confirmed_id'] == again['intent']
    for name in ('intent', 'confirmed_id', 'journal_sha256'):
        assert again.pop(name) != runs[-1].pop(name)
    assert again == runs[-1]

    names = set()
    for log, count in [('host', 3), ('host-explicit', 3), ('regression', 18), ('fixture', 8)]:
        data = (HERE / (log + '.log')).read_text()
        passed = re.findall(r'^(test_\w+) .*? \.\.\. ok$', data, re.M)
        assert len(passed) == count and data.rstrip().endswith('OK')
        names.update(passed)
    assert len(names) == 22
    assert 'FAILED (failures=2)' in (HERE / 'before.log').read_text()
    assert 'AssertionError: 523' in (HERE / 'wrong-trace.log').read_text()
    assert "KeyError: 'Q4T_RETAINED_SOURCE_PATH'" in (HERE / 'host-missing-fixture.log').read_text()
    print('Verified task creation refusal, kernel cleanup, four journal handoffs and 22 checks.')


if __name__ == '__main__':
    verify()

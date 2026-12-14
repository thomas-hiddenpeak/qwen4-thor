"""Validate the three CPU controller runs without touching the installed service."""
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
    host = read('thor.json')
    binding = read(PREVIOUS / 'bindings.json')
    assert 'Thor' in host['model'] and host['arch'] == 'aarch64'
    assert host['models'] == host['gpu_actions'] == 0 and host['stored_journal_runs'] == 3
    assert host['previous_controller'] == binding['candidate']['profile_controller.py']
    assert host['retained_readers'] == binding['retained']
    cases = ('cached', 'host_low', 'host_unknown', 'memcg_missing', 'oom', 'not_ready')
    assert read('before.json') == dict.fromkeys(cases, True)
    assert read('after.json') == rerun('decision.py') == dict.fromkeys(cases, False)
    trace = PREVIOUS / 'kernel.json'
    rows = read(trace)['samples']
    assert len(rows) == 65
    for row in rows[30:32]:
        assert row['memory_events']['high'] == 0
        assert row['memcg']['memory.current'] + (10 << 20) < row['high_bytes']
    assert rows[30]['binding_sha256'] == rows[31]['binding_sha256']
    for key in ('max', 'oom', 'oom_kill', 'oom_group_kill'):
        assert rows[31]['memory_events'][key] > rows[30]['memory_events'][key]
    assert read(ISSUED / 'issued.json')['publication']['publication_revision'] == 782
    packages = read(ISSUED / 'registration/packages.json')
    runs = read('replay.json')
    assert [r['role'] for r in runs] == ['primary', 'fallback', 'candidate']
    assert [r['planned_at'] for r in runs] == [522, 522, 643]
    for r in runs:
        assert r['arch'] == 'aarch64' and r['cleaned']
        assert r['trace_sha256'] == sha256(trace.read_bytes()).hexdigest()
        assert r['model_starts'] == r['gpu_actions'] == 0
        assert r['prepared_at'] == 521 and r['receipt_at'] == 522
        assert r['held_polls'] == r['planned_at'] - r['receipt_at']
        assert r['intent'] == r['confirmed_id'] and r['charges'] == 2
        assert r['pending_revision'] == 4 and r['final_revision'] == 5
        assert len(r['sources']) == 10
        role = r['role']
        if role == 'candidate':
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
    for log, count in [('host', 3), ('handoff', 7), ('regression', 24)]:
        data = (HERE / (log + '.log')).read_text()
        passed = re.findall(r'^(test_\w+) .*? \.\.\. ok$', data, re.M)
        assert len(passed) == count and data.rstrip().endswith('OK')
        names.update(passed)
    assert len(names) == 34
    assert 'FAILED (failures=2)' in (HERE / 'initial-unit.log').read_text()
    print('Verified 34 checks, six negative cases and three Thor journal handoffs.')


if __name__ == '__main__':
    verify()

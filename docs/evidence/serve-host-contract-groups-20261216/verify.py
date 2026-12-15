"""Replay timing attribution and verify the targeted two-process native run."""
from hashlib import sha256
import gzip
import json
from pathlib import Path
import re
import sys


HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
PREVIOUS = HERE.parent / 'serve-guardian-readers-20261215'
CURRENT = HERE.parent / 'serve-responses-group-20261215'
sys.path.insert(0, str(ROOT))
from tools.ci.host_registry import partition


def read(p):
    return json.loads(p.read_bytes())


def timing():
    previous = read(PREVIOUS / 'issued.json')['phase_host_suite']
    current = read(CURRENT / 'issued.json')['phase_host_suite']
    incomplete = read(CURRENT / 'registration/phase-incomplete.json')
    totals = read(HERE / 'timing.json')
    assert set(totals) == {'previous', 'timeout', 'rerun'}
    assert totals['timeout']['log_sha256'] == incomplete['failed_step_log_sha256']
    counts = dict(previous=previous['passed'], rerun=current['passed'],
                  timeout=incomplete['partial_suite']['passed_before_timeout'])
    for key, row in totals.items():
        path = HERE / (key + '-timing.json.gz')
        entries = json.loads(gzip.decompress(path.read_bytes()))
        assert len(entries) == row['count'] == counts[key]
        assert row['complete'] == (key != 'timeout')
        names = [name.encode() for name, _ in entries]
        assert len(set(names)) == len(names)
        assert all(type(dt) is int and dt >= 0 for _, dt in entries)
        if key == 'timeout':
            h = sha256(b'\n'.join(names)).hexdigest()
            assert h == incomplete['partial_suite']['passed_names_sha256']
        groups = partition(b'\n'.join(names))
        assert sorted(sum(groups.values(), [])) == sorted(names)
        spacing = {name.encode(): interval for name, interval in entries}
        assert sum(spacing.values()) // 1000000 == int(row['duration'])
        for label, group in groups.items():
            data = row['groups'][label]
            seconds = sum(spacing[name] for name in group) / 1000000
            assert data['cases'] == len(group)
            assert data['observed_spacing_seconds'] == round(seconds, 3)


def native():
    config = read(HERE / 'configuration.json')
    assert config['name'] == 'q4t_public_host_contracts'
    assert config['command'][1:] == ['-IB', 'input/tools/ci/host_registry.py', 'setup/q4t_host_tests']
    assert config['timeout'] == 600
    text = (ROOT / 'tests/host/CMakeLists.txt').read_text()
    assert 'set_tests_properties(q4t_public_host_contracts PROPERTIES TIMEOUT 600' in text
    assert 'tools/ci/host_registry.py' in text
    build = read(HERE / 'build.json')
    for source, digest in build['sources'].items():
        assert sha256((ROOT / source).read_bytes()).hexdigest() == digest
    names = (HERE / 'registry.txt').read_bytes().splitlines()
    log = (HERE / 'native.log').read_bytes()
    passed = re.findall(rb'^\[PASS\] (\w+)$', log, re.M)
    assert sorted(passed) == sorted(names) and len(set(names)) == 26
    assert b'[SKIP]' not in log and b'[FAIL]' not in log
    assert re.findall(rb'^\d+ tests, .*$', log, re.M) == [b'26 tests, 26 passed, 0 failed, 0 skipped']
    assert b'batch_jsonl_actual_200mb_50000_rows_keep_one_line_buffer' in passed
    expected = partition(b'\n'.join(names))
    assert partition(b'\n'.join(passed)) == expected
    assert len(expected['batch']) == 17 and len(expected['other']) == 9
    for label, entries in expected.items():
        count = len(entries)
        assert f'[{label}] {count} tests, {count} passed, 0 failed, 0 skipped'.encode() in log
    assert 'Ran 5 tests' in (HERE / 'test.log').read_text()
    assert (HERE / 'test.log').read_text().rstrip().endswith('OK')


if __name__ == '__main__':
    native()
    timing()
    print('Native registry completeness and three CI log inventories verified.')

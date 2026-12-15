"""Check the packaged clients, native public codes and original mock transport records."""
import gzip
import hashlib
import json
from pathlib import Path
import re
import runpy

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
PRIOR = HERE.parent / 'serve-client-citation-history-20261216'
BASE = HERE.parent / 'serve-responses-group-20261215'
FAULT = HERE.parent / 'serve-response-reconcile-memory-20261216'
READERS = {'tools/serve_responses/stream_client.' + suffix for suffix in ('mjs', 'py')}


def read(name, directory=HERE):
    value = (directory / name).read_bytes()
    return json.loads(gzip.decompress(value) if name.endswith('.gz') else value)


def clients():
    proof, prior = read('readback.json'), read('readback.json', PRIOR)
    files = proof['files']
    assert not proof['model_starts'] and not proof['live_tool_requests']
    assert len(files) == 8 and files.keys() == prior['files'].keys()
    assert {k for k in files if files[k] != prior['files'][k]} == READERS
    assert proof['previous_archive_sha256'] == prior['final_archive_sha256'] != proof['final_archive_sha256']
    for path, digest in files.items():
        assert hashlib.sha256((ROOT / path).read_bytes()).hexdigest() == digest
    packages = read('registration/packages.json', BASE)
    for role in ('primary', 'fallback'):
        original = packages[role]
        observed = proof['packages'][role]
        assert original['manifest_sha256'] == observed['manifest_sha256']
        for key in READERS:
            assert observed['client_files'][key] == original['client_files'][key] != files[key]

    native = (ROOT / 'src/server/responses_output.cpp').read_text()
    codes = re.findall(r'"([a-z0-9_]+)"', native.split('known[] = {', 1)[1].split('};', 1)[0])
    assert len(set(codes)) == len(codes) == 21
    for suffix, marker in (('py', '_FAILURE_CODES = frozenset(('), ('mjs', 'const failureCodes = new Set([')):
        source = (ROOT / 'tools/serve_responses' / ('stream_client.' + suffix)).read_text()
        assert re.findall(r"'([a-z0-9_]+)'", source.split(marker, 1)[1].split('\n\n', 1)[0]) == codes
    # Only the missing-diagnostics branch was changed between the first SDK
    # pass and the targeted repeat on Python. Node bytes stayed identical.
    start = source.index('function checkTerminalDetails')
    assert 'completed_at' in source[start:source.index('function verifyTerminal')]
    py = (ROOT / 'tools/serve_responses/stream_client.py').read_text()
    begin = py.index('    if not any(_progress_has(resource, k)', py.index('def _check_terminal_details'))
    end = py.index("    if status == 'failed':", begin)
    prior_branch = """    native = _progress_has(resource, 'created_at') and _progress_has(resource, 'store')
    if not native and not any(_progress_has(resource, k)
                              for k in ('error', 'incomplete_details', 'completed_at')):
        return
"""
    assert hashlib.sha256((py[:begin] + prior_branch + py[end:]).encode()).hexdigest() == proof['intermediate_python']


def contracts():
    logs = read('tests.json.gz')
    assert 'failures=2, errors=1' in logs['red-py']
    assert 'FAILED (failures=21)' in logs['before-py'] and '# fail 2' in logs['before-js']
    for key, total in (('py', 138), ('plus-py', 3), ('final-py', 4)):
        assert f'Ran {total} tests' in logs[key] and logs[key].endswith('OK\n')
        assert logs[key].count(' ... ok\n') == total
    for key, total in (('js', 131), ('plus-js', 3)):
        assert f'# tests {total}\n' in logs[key] and f'# pass {total}\n' in logs[key]
        assert '# fail 0\n' in logs[key] and '# skipped 0\n' in logs[key]
    assert len(logs['fields'].splitlines()) == 9
    assert all("'store'" in line and 'False True True' in line for line in logs['fields'].splitlines())


def transport():
    rows = read('sdk.json.gz')
    data = runpy.run_path(str(HERE / 'responses_cases.py'))['scenarios'](FAULT / 'http.json.gz')
    positive = {'original', 'healthy', 'quota', 'provider', 'cancelled', 'filtered', 'prompt'}
    negative = {'private', 'absent', 'null', 'wrong_status', 'timestamp', 'mixed', 'message',
                'malformed_type', 'wrong_reason', 'missing_details', 'stripped'}
    assert set(data) == {mode + '-' + label for mode in ('json', 'sse', 'lookup')
                         for label in positive | negative
                         if mode != 'sse' or label not in ('healthy', 'cancelled', 'wrong_status')}
    device = read('http.json.gz', FAULT)
    original = json.loads(device['fault']['wire']['interrupted.wire'])
    assert original['error']['code'] == 'server_error'
    assert original['error']['type'] == 'background_execution_interrupted'
    assert data['json-original']['saved'] == original
    assert data['json-healthy']['saved'] == json.loads(device['finish']['wire']['completed.wire'])
    versions = {'python-2.8.1', 'python-2.33.0', 'python-3.42.1', 'python-3.55.1'}
    assert set(rows['after-extra']) == versions
    versions |= {'node-6.34.0', 'node-7.47.0'}
    assert all(set(rows[key]) == versions for key in ('sdk-before', 'before-extra', 'after'))
    missed = good = bad = repeated = 0
    for name in versions:
        prefixes = ('sync-', 'async-') if name.startswith('python-') else ('',)
        cases = {prefix + key: key for prefix in prefixes for key in data}
        extra = {k for k in cases if k.endswith(('-healthy', '-stripped'))}
        assert set(rows['before-extra'][name]) == extra
        assert set(rows['sdk-before'][name]) == set(cases) - extra
        before = rows['sdk-before'][name] | rows['before-extra'][name]
        after = rows['after'][name]
        assert set(after) == set(cases)
        repeat = rows['after-extra'].get(name, {})
        assert set(repeat) == {k for k in cases if k.endswith('-stripped') and name.startswith('python-')}
        repeated += len(repeat)
        for key, scenario in cases.items():
            mode, label = scenario.split('-', 1)
            expected = label in positive
            assert data[scenario]['expect'] == expected
            calls = {'json': ['GET'], 'lookup': ['POST', 'GET'], 'sse': ['POST']}[mode]
            def result(ok):
                return dict(ok=ok, calls=calls, position=None if mode == 'json' else int(mode == 'sse' and ok))
            assert before[key] == result(True)
            if key in repeat:
                assert after[key] == result(name == 'python-2.8.1' or mode != 'sse')
                missed += int(after[key]['ok'])
            assert repeat.get(key, after[key]) == result(expected)
            if expected:
                good += 1
            else:
                bad += 1
    assert (good, bad, missed, repeated) == (190, 320, 18, 24)
    print(f'L1: 6 SDKs, {good} valid, {bad} rejected, {repeated} targeted Python reads, no extra POST')


if __name__ == '__main__':
    if not __debug__:
        raise RuntimeError('Verification requires assertions enabled')
    clients()
    contracts()
    transport()

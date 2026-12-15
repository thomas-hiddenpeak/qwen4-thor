"""Check the new handoff against both packages and the captured Thor responses."""
import gzip
import hashlib
import json
from pathlib import Path
import runpy

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
PRIOR = HERE.parent / 'serve-stored-chat-replay-20261216'
BASE = HERE.parent / 'serve-responses-group-20261215'
SHELL = HERE.parent / "serve-shell-file-citations-20261216"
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

    assert proof['original_http_sha256'] == hashlib.sha256((SHELL / 'http.json.gz').read_bytes()).hexdigest()
    for local, prior in [('responses_python.py', 'replay.py'), ('responses_node.mjs', 'replay.mjs')]:
        assert (HERE / local).read_bytes() == (SHELL / prior).read_bytes()


def contracts():
    logs = read('tests.json.gz')
    assert 'Ran 141 tests' in logs['py'] and logs['py'].endswith('OK\n')
    assert logs['py'].count(' ... ok\n') == 141
    assert '# tests 133\n' in logs['js'] and '# pass 133\n' in logs['js']
    assert '# fail 0\n' in logs['js'] and '# skipped 0\n' in logs['js']
    for test in ['sandbox uses unicode offsets and decodes exactly once',
                 'container source must precede the message and survive recovery']:
        assert 'test_' + test.replace(' ', '_') in logs['py']
        assert test in logs['js'].lower()


def official():
    records = read('sdk.json.gz')
    proof = read('readback.json')
    captured = read('http.json.gz', SHELL)['wire']
    scenarios = runpy.run_path(str(HERE / 'responses_cases.py'))['scenarios'](SHELL / 'http.json.gz')
    assert len(scenarios) == 64
    expected = {'node-6.34.0', 'node-7.47.0', 'python-2.8.1', 'python-2.33.0', 'python-3.42.1', 'python-3.55.1'}
    assert len(expected) == proof['sdk_versions']
    ends = {}
    for label in ('direct', 'program'):
        events = [json.loads(line[5:]) for line in captured[label + '.wire'].splitlines()
                  if line.startswith('data:') and line[5:].strip() != '[DONE]']
        ends[label] = events[-1]['sequence_number']
        saved = json.loads(captured[label + '-stored.wire'])
        assert events[-1]['response']['output'] == saved['output']
        for mode in ('json', 'legacy', 'sse', 'lookup'):
            for attack in ('clean', 'filename', 'wrong_owner', 'moved', 'truncated', 'bad_file_id', 'path', 'newline'):
                row = scenarios[label + '-' + mode + '-' + attack]
                assert row['expect'] == (attack == 'clean') == (row['saved'] == saved)
                assert row['request'] == json.loads(captured[label + '.json'])
                diffs = row['saved']['output'][-1]['content'][0]['annotations'][0]
                original = saved['output'][-1]['content'][0]['annotations'][0]
                assert (diffs == original) == row['expect']
                if mode == 'sse':
                    stream = [json.loads(line[5:]) for line in row['stream'].splitlines()
                              if line.startswith('data:') and line[5:].strip() != '[DONE]']
                    assert stream[-1]['response']['output'] == row['saved']['output']
                    assert [e['annotation'] for e in stream if 'annotation' in e] == [diffs]
    assert records.keys() == {'before', 'after'}
    for build, reports in records.items():
        assert set(reports) == expected
        good = bad = gets = posts = 0
        for sdk, rows in reports.items():
            prefixes = [''] if sdk.startswith('node') else ['sync-', 'async-']
            assert len(rows) == len(prefixes) * len(scenarios)
            for prefix in prefixes:
                for case, scenario in scenarios.items():
                    label, mode, attack = case.split('-')
                    row = rows[prefix + case]
                    accepted = build == 'before' or scenario['expect']
                    assert row['ok'] is accepted, (sdk, case, build)
                    calls = ['POST'] if mode == 'sse' else ['POST', 'GET'] if mode == 'lookup' else ['GET']
                    assert row['calls'] == calls
                    gets += calls.count('GET')
                    posts += calls.count('POST')
                    if mode == 'sse':
                        if accepted:
                            assert row['position'] == ends[label]
                        else:
                            assert 0 <= row['position'] < ends[label]
                    else:
                        assert row['position'] == (0 if mode == 'lookup' else None)
                    good += scenario['expect']
                    bad += not scenario['expect']
        assert good == proof['valid_per_build'] == 80 and bad == proof['invalid_per_build'] == 560
        assert gets == proof['simulated_get_per_build'] == 480 and posts == proof['simulated_post_per_build'] == 320


if __name__ == '__main__':
    clients()
    contracts()
    official()
    print('L1 container citations. 141 Python and 133 Node tests. Six SDK versions retained 80 valid reads and rejected 560 inconsistent reads.')

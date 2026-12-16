"""Check original observations against their exact native and standalone inputs."""
from hashlib import sha256
import gzip
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(HERE))
from compare import samples
from edges import corpus
from replay import samples as streams


def read(name, folder=HERE):
    raw = (folder/name).read_bytes()
    return json.loads(gzip.decompress(raw) if name.endswith('.gz') else raw)


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def native(report):
    prior = HERE.parent/'serve-grammar-step-deadline-20261216'
    anchor = read('native.json', prior)
    original = read('sources.json.gz', prior)
    assert len(original) == 1152
    for name, build in report['build'].items():
        assert build['inputs'] == len(original)
        assert build['linked']['libq4t_server.a'] == anchor['server']
        if name != 'binding':
            assert build['predecessor_manifest'] == anchor['source_manifest']
        for file, checksum in build['test_sources'].items():
            source = HERE/file if (HERE/file).exists() else ROOT/'src/server'/file
            assert digest(source) == checksum
        current = name not in ('binding', 'legacy')
        assert ('schema_idna.cpp' in build['test_sources']) == current
        assert ('grammar_worker.cpp' in build['test_sources']) == (name == 'fault')
        if current:
            assert build['changed']['src/server/schema_idna.cpp'] == digest(ROOT/'src/server/schema_idna.cpp')
    for name in ('schema_string.cpp','schema_string.h','schema_idna.h','grammar_worker.cpp','schema_token_guard.cpp'):
        path = 'src/server/'+name
        assert original[path] == digest(ROOT/path)
    logs = report['logs']
    assert '[FAIL] schema_string_idna_bidi_digits_are_checked_per_label' in logs['legacy']
    assert '13 tests, 13 passed, 0 failed, 0 skipped' in logs['unit']
    assert '[PASS] schema_worker_idna_and_exact_number_constraints_use_same_path' in logs['worker']
    assert '[PASS] schema_guard_dependency_error_is_not_an_invalid_candidate' in logs['worker']
    injection = 'schema_worker_dependency_and_resource_errors_recover_per_request'
    assert '[FAIL] '+injection in logs['worker']
    assert '[PASS] '+injection in logs['fault'] and '1 tests, 1 passed' in logs['fault']


def clients(report):
    release = read('readback.json')
    old = read('readback.json', HERE.parent/'serve-prompt-receipt-20261216')
    assert release['previous_archive_sha256'] == old['final_archive_sha256']
    assert len(release['files']) == 8 and len(release['changed']) == 4
    for name, checksum in release['files'].items():
        assert digest(ROOT/name) == checksum
        assert (name in release['changed']) == (old['files'][name] != checksum)
        assert (report['intermediate']['files'][name] != checksum) == name.endswith(('stream_client.py','stream_client.mjs'))
    rows = list(samples(ROOT))
    assert len(rows) == 495 and sum(t['expected'] for t in rows) == 159
    assert sum(t['suite']=='pinned' for t in rows) == 439
    fingerprint = sha256(json.dumps(rows, sort_keys=True).encode()).hexdigest()
    before, after = report['before'], report['after']
    assert before['vectors'] == after['vectors'] == fingerprint
    assert len(before['checks']) == len(after['checks']) == 4
    for name, check in before['checks'].items():
        assert check['rejected_valid'] == 0 and check['allowed_invalid'] == len(check['indices'])
        assert check['allowed_invalid'] == (331 if 'chat_tool' in name else 336)
        assert all(not rows[i]['expected'] for i in check['indices'])
        assert after['checks'][name] == dict(rejected_valid=0,allowed_invalid=0,indices=[])
    assert report['edge_first']['errors'] == {'python':1,'node':41}
    assert report['edge_native']['errors'] == {'python':0,'node':40}
    edges = report['edges']
    assert edges['oracle'] == report['edge_native']['oracle']
    assert edges['cases'] == len(set(corpus())) == 2046
    assert edges['valid'] == 734 and edges['invalid'] == 1312
    assert edges['errors'] == {'python':0,'node':0}
    for suite, count in [('test_chat_client.py',115),('test_chat_client.mjs',123),
                         ('test_stream_client.py',149),('test_stream_client.mjs',140),('migration',18)]:
        text = report['logs'][suite]
        if suite.endswith('.mjs'):
            assert f'# pass {count}\n# fail 0' in text and '# skipped 0' in text
        else:
            assert f'Ran {count} tests in ' in text and text.strip().endswith('OK')


def sdk(report):
    cases = streams(ROOT)
    first, result = report['initial_sdk'], report['sdk']
    assert len(cases) == 20 and result['network'] is False
    assert first['payload'] == result['payload'] == sha256(json.dumps(cases).encode()).hexdigest()
    assert first['results'].keys() == result['results'].keys() == {
        'node-6.34.0','node-7.47.0','python-2.8.1','python-2.33.0','python-3.42.1','python-3.55.1'}
    total = 0
    for version, rows in result['results'].items():
        assert first['results'][version]['error'] == 1
        assert rows['version'] == version.split('-')[1] and rows['cases'].keys() == cases.keys()
        for key, entries in rows['cases'].items():
            c = cases[key]
            assert set(entries) == ({'node'} if version.startswith('node') else {'sync','asynchronous'})
            for r in entries.values():
                assert r['calls'] == ['POST','GET','GET','GET']
                assert r['status'] == 'completed' and r['version'] == c['version']
                assert r['id'] == c['id'] and r['position'] == c['last'] and r['tools'] == c['tools']
                assert len(r['failures']) == 2
                for failure in r['failures']:
                    assert failure['id'] == c['id'] and failure['position'] == c['position']
                    assert not failure['saw_output'] and failure['exception']=='ResponseStreamProtocolError'
                total += 1
    assert total == 200


def continuity():
    host = read('thor.json')
    assert host['isolated_sqlite'] and not host['automatic_migration'] and not host['real_ledger_modified']
    assert host['model_starts'] == host['live_tool_requests'] == host['repeated_reads'] == 0
    assert host['prior_snapshot'] == digest(HERE/'source-history.tar.gz')
    assert host['approved_runtime'] == digest(ROOT/'tools/project_tasks/compatible_runtimes.json')
    assert host['source'] == read('upgrade.json')['commit'] == (HERE/'base.txt').read_text().strip()
    from continuity import verify
    results = verify()
    assert results == read('task-replay.json') and 2*len(results) == host['recorded_tls_messages'] == 12


if __name__ == '__main__':
    report = read('observations.json.gz')
    native(report)
    clients(report)
    sdk(report)
    continuity()
    print('Verified 16 native checks, 527 client tests, 18 migrations, 2541 comparisons per path and 200 SDK recoveries.')

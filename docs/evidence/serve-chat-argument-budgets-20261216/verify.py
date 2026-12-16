"""Verify SDK re-submissions, tool argument limits and the packaged readers offline."""
from hashlib import sha256
import gzip
import json
from pathlib import Path
import sys
from urllib.parse import parse_qs

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(HERE))
from roundtrip import batch, pin
from comparison import cases

PRIOR = HERE.parent / 'serve-stored-vision-contracts-20261216'
ISSUED = HERE.parent / 'serve-storage-guard-release-20261216'
READERS = {'tools/examples/chat_client.py', 'tools/examples/js/chat_client.mjs'}


def read(name, root=HERE):
    raw = (root / name).read_bytes()
    return json.loads(gzip.decompress(raw) if name.endswith('.gz') else raw)


def identities():
    current = read('readback.json')
    previous = read('readback.json', PRIOR)
    assert current['previous_archive_sha256'] == previous['final_archive_sha256']
    assert current['final_archive_sha256'] != current['previous_archive_sha256']
    assert current['model_starts'] == current['live_tool_requests'] == 0
    assert current['files'].keys() == previous['files'].keys()
    assert len(current['files']) == 8 and set(current['changed']) == READERS
    for name, digest in current['files'].items():
        assert sha256((ROOT / name).read_bytes()).hexdigest() == digest
        assert (previous['files'][name] != digest) == (name in READERS)
    pub = read('issued.json', ISSUED)['publication']
    packages = read('registration/packages.json', ISSUED)
    assert pub['publication_revision'] == current['registered_revision'] == 792
    for role in ('primary', 'fallback'):
        pkg = packages[role]
        assert pkg['manifest_sha256'] == pub[role] == current['packages'][role]['manifest_sha256']
        for name in READERS:
            assert current['packages'][role]['client_files'][name] == pkg['client_files'][name]
            assert current['files'][name] != pkg['client_files'][name]


def matrix(proof):
    before, after = proof['before'], proof['after']
    valid = {'object', 'utf8', 'empty-64', 'leaf-64', 'mapping-64', 'values-65536',
             'keys-65535', 'unpaired-in-text', 'over-structured-cap'}
    assert len(after) == 75 and before.keys() == after.keys()
    assert proof['cases'] == {key: sha256(raw.encode()).hexdigest() for key, raw in cases()}
    assert after.keys() == {key + '/' + shape for key in proof['cases']
                            for shape in ('flat', 'nested', 'identified')}
    for label, row in after.items():
        key, shape = label.split('/')
        ready = key in valid
        expected = [ready or shape == 'identified', ready, int(ready)]
        assert before[label]['native'] == expected
        assert row == {who: expected for who in ('native', 'python', 'node')}
    for who, changes in [('python', 27), ('node', 21)]:
        assert sum(row[who] != row['native'] for row in before.values()) == changes
    assert sum('SyntaxError' in row['node'] for row in before.values()) == 9
    return after


def sdk(rows, after):
    requests = batch(after)
    assert len(requests) == 17 and set(rows) == {
        'python-2.8.1', 'python-2.33.0', 'python-3.42.1', 'python-3.55.1',
        'node-6.34.0', 'node-7.47.0'}
    for records in rows.values():
        assert records.keys() == requests.keys()
        for key, receipt in records.items():
            request = requests[key]
            assert receipt['messages'] == pin(request['expected']) and receipt['posts'] == 1
            assert len(receipt['gets']) == len(request['pages']) == 2
            for i, query in enumerate(receipt['gets']):
                want = dict(limit=['100'], order=['asc'])
                if i:
                    want['after'] = [request['pages'][i - 1]['last_id']]
                assert parse_qs(query, strict_parsing=True, keep_blank_values=True) == want


def continuity():
    from continuity import verify
    assert verify() == read('task-replay.json')
    device = read('thor.json')
    assert device['arch'] == 'aarch64' and 'Thor' in device['model']
    assert device['source'] == (HERE/'base.txt').read_text().strip()
    assert not any(device[k] for k in ('automatic_migration', 'real_ledger_modified',
                                      'model_starts', 'live_tool_requests', 'repeated_reads'))
    assert device['approved_runtime'] == sha256((ROOT/'tools/project_tasks/compatible_runtimes.json').read_bytes()).hexdigest()
    assert device['prior_snapshot'] == sha256((HERE/'source-history.tar.gz').read_bytes()).hexdigest()
    logs = read('tests.json.gz')['logs']
    failed = 'test_accepted_archive_verifiers_still_reconstruct_actual_old_tasks'
    prior, retry = logs['migration-01'], logs['migration-05']
    # The mixed-import run isn't evidence of clean-checkout replay.
    assert all('AssertionError' in logs[name] for name in ('migration-02', 'migration-03'))
    assert 'FileNotFoundError' in logs['migration-04'] and 'offline-verification' in logs['migration-04']
    assert 'FAILED (errors=1)' in logs['migration-04']
    binding = 'Bound candidate Chat and registry ' + read('readback.json')['files']['tools/examples/chat_client.py']
    assert retry.startswith(binding + ' ' + device['approved_runtime'] + '\n')
    assert 'Traceback' not in retry and 'FAILED' not in retry
    assert prior.count(' ... ok\n') == 17 and 'FAILED (errors=1)' in prior
    assert 'ERROR: ' + failed in prior and 'tools.serve_retention' in prior
    assert failed in retry and 'Ran 1 test' in retry and retry.rstrip().endswith('OK')


def contracts():
    report = read('tests.json.gz')
    assert 'generated contract drift:' in report['logs']['semantics-01']
    assert not report['logs']['semantics'].strip()
    fingerprints = read('serve-input-semantics-v1.json', ROOT/'docs')['sources_sha256']
    assert all(fingerprints[name] == read('readback.json')['files'][name] for name in READERS)
    build = report['build']
    source = HERE.parent / 'serve-moe-stream-release-20261216'
    assert build['test_sources'] == {'probe.cpp': sha256((HERE / 'probe.cpp').read_bytes()).hexdigest()}
    assert build['linked'] == read('unit.json.gz', source)['build']['linked']
    assert build['changed'] == {k: pair[1] for k, pair in read('native.json', source)['changed'].items()}
    for key, count in (('py', 114), ('bridge', 16), ('receipts', 23)):
        log = report['logs'][key]
        assert f'Ran {count} tests' in log and log.rstrip().endswith('OK')
    assert all('# ' + field in report['logs']['js'] for field in
               ('tests 122', 'pass 122', 'fail 0', 'skipped 0'))


if __name__ == '__main__':
    identities()
    continuity()
    contracts()
    proof = read('comparison.json.gz')
    sdk(proof['sdk'], matrix(proof))
    print('Verified 75 native comparisons, 275 client and 18 migration contracts, 204 SDK reads and 102 mock re-submissions.')

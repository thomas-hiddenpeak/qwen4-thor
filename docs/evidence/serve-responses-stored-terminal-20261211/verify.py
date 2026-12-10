"""Verify rev744's two tool answers against the captured HTTP exchanges and GPU leases."""
import gzip
import hashlib
import json
from pathlib import Path
import runpy
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
PRIOR = HERE.parent / 'serve-responses-stream-recovery-20261210'


def read(path):
    return json.loads(path.read_bytes())


def digest(content):
    return hashlib.sha256(content).hexdigest()


def verify_live(directory=HERE):
    sys.path.insert(0, str(ROOT))
    from tools.evalscope.nvml_process_query import verify_lease_samples

    previous = runpy.run_path(str(PRIOR / 'verify.py'))
    issue = read(PRIOR / 'issued.json')
    published = issue['publication']
    capture = read(directory / 'followthrough.json')
    assert capture['source_issued_sha256'] == digest((PRIOR / 'issued.json').read_bytes())
    assert capture['initial_attempts_sha256'] == digest((PRIOR / 'followthrough-attempts.json').read_bytes())
    failed = read(PRIOR / 'followthrough-attempts.json')
    assert failed['revision'] == capture['revision'] == published['publication_revision'] == 744
    assert failed['status'] == 'ENV_ABORT' and failed['live_http_requests'] == 0
    assert failed['live_model_starts'] + capture['model_starts'] == capture['total_model_starts_including_prior_attempts']
    earlier = [previous['verify'](PRIOR, name, 'wire') for name in ('native.json', 'packaged.json')]
    previous['verify_continuations'](directory, published, earlier[0][1] | earlier[1][1], earlier[0][2] | earlier[1][2])
    raw = (directory / capture['leases']).read_bytes()
    assert digest(raw) == capture['leases_sha256']
    leases = json.loads(gzip.decompress(raw))
    assert leases.keys() == capture['roles'].keys() == {'primary', 'fallback'}
    sample_ids = set()
    for name, data in leases.items():
        role = capture['roles'][name]
        assert role['reader'] == earlier[1][0]['roles'][name]['reader']
        assert role['binary'] == earlier[1][0]['roles'][name]['binary']
        assert digest(data['exit.json'].encode()) == role['lease_sha256']
        exit_info = json.loads(data['exit.json'])
        samples = [json.loads(line) for line in data['nvml-queries.jsonl'].splitlines()]
        verify_lease_samples(exit_info, samples)
        assert exit_info['poll_interval_seconds'] == 1 and exit_info['lease_inherited_by_child']
        assert len(samples) == role['strict_samples'] and samples[-1]['pids'] == []
        assert {pid for s in samples for pid in s['pids']} == {role['model_pid']}
        assert role['cleanup']['models'][0][0] == role['model_pid']
        ids = {s['request_id'] for s in samples}
        assert ids.isdisjoint(sample_ids)
        sample_ids.update(ids)
    print(f'Verified both independent strict leases with {len(sample_ids)} samples.')


def verify_lookup(directory=HERE):
    report = read(directory / 'stored-lookup.json')
    archive = (directory / report['canonical_http']['file']).read_bytes()
    assert digest(archive) == report['canonical_http']['sha256']
    http = json.loads(gzip.decompress(archive))
    assert http['source_sha256'] == report['inputs']
    assert http['native_fixture_sha256'] == report['fixture']['binary_sha256']
    assert all(report['source_files'][name] == pin for name, pin in http['readers'].items())
    assert len(http['sdks']) == 6 and http['modes'] == 18 and http['model_starts'] == 0
    requests = 0
    for sdk, modes in http['sdks'].items():
        assert set(modes) == ({'async', 'sync', 'async_strict', 'sync_strict'} if sdk.startswith('python-') else {'async'})
        for mode, cases in modes.items():
            assert set(cases) == {'cancelled', 'complete_stream', 'complete_empty', 'lookup_404'}
            for name, case in cases.items():
                exchanges = case['exchanges']
                codes = [200] if name == 'complete_stream' else [200, 404 if name == 'lookup_404' else 200]
                assert [item['status'] for item in exchanges] == codes
                assert [item['stream'] for item in exchanges] == [True, False][:len(codes)]
                assert all(item['mode'] == mode and item['case'] == name for item in exchanges)
                assert case['last_sequence'] == (21 if name == 'cancelled' else 8)
                assert case['lookup_ids'] == ([] if name == 'complete_stream' else [case['response_id']])
                assert case['sdk_error'] == ('NotFoundError' if name == 'lookup_404' else None)
                if name in ('complete_empty', 'lookup_404'):
                    assert exchanges[0]['body_sha256'] == digest(b'')
                requests += len(codes)
    assert requests == http['requests'] == report['sdk_requests'] == 126
    print(f'Verified {requests} native Responses GETs across 18 SDK modes.')


if __name__ == '__main__':
    if not __debug__:
        raise SystemExit('Run with Python assertions enabled.')
    verify_live()
    verify_lookup()

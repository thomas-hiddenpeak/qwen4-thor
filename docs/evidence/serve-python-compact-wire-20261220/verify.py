"""Check the old and new SDK observations against each retained request and reply."""
import gzip
import hashlib
import json
from pathlib import Path
import runpy

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
FILES = json.loads((HERE/'files.json').read_bytes())
CASES = runpy.run_path(str(HERE/'cases.py'))


def check_mode(tag, old, new, example, mode):
    previous = dict(old[mode])
    illustration = dict(example[mode])
    actual = dict(new[mode])
    workload = dict(new.get(mode+'-workload', {}))
    valid = native = failures = 0
    for row, content, status, headers in CASES['cases'](tag):
        key = row['key']
        path = '/v1/responses/compact'+('?'+row['query'] if row['query'] else '')
        sent = [[path, CASES['digest'](row['request'])]]
        if key.split('/')[1] in CASES['BASE']:
            assert previous.pop(key) == ['accepted', sent]
            assert illustration.pop(key) == [path]+(['/v1/responses'] if row['valid'] else [])
            failures += not row['valid']
        outcome = str(status) if status >= 300 else 'rejected'
        if status == 401 and tag != 'python-2.8.1':
            assert workload.pop(key) == ['401', sent]
        if row['valid']:
            outcome = 'sent'
            valid += 1
            body = CASES['resume'](row)
            saved = row['window']['output']
            assert body['input'][:len(saved)] == saved
            if '/native-' in key:
                assert row['reply']['object'] == 'response'
                native += 1
            sent.append(['/v1/responses', CASES['digest'](body)])
        assert actual.pop(key) == [outcome, sent], (tag, mode, key)
    assert not (previous or illustration or actual or workload)
    assert (len(new[mode]), valid, native, failures) == (459, 113, 5, 12)


def main():
    for name, sha in FILES['new'].items():
        assert hashlib.sha256((ROOT/'tools/serve_responses'/name).read_bytes()).hexdigest() == sha
    assert set(FILES['new']) == set(FILES['old']) == {'compact_client.py','write_client.py','program_client.py','stream_client.py'}
    assert [k for k in FILES['new'] if FILES['old'][k] != FILES['new'][k]] == ['compact_client.py']
    assert (HERE/'example.py').read_text() in (ROOT/'docs/SERVE_ACCESS.md').read_text()
    data = json.loads(gzip.decompress((HERE/'observations.json.gz').read_bytes()))
    assert set(data) == {'python-'+v for v in ('2.8.1', '2.33.0', '3.42.1', '3.55.1')}
    for tag, runs in data.items():
        assert runs['old']['sdk'] == runs['new']['sdk'] == tag
        assert runs['old']['pydantic'] == runs['new']['pydantic']
        assert 'Ran 20 tests' in runs['unit'] and runs['unit'].rstrip().endswith('OK')
        assert runs['unit'].count(' ... ok\n') == 20
        review = runs['review']
        assert {k: v['expected'] for k, v in review.items()} == {
            row['key']: row['valid'] for row, *_ in CASES['cases'](tag) if '/review-' in row['key']}
        assert len(review) == 80
        assert sum(r['actual'] and not r['expected'] for r in review.values()) == 60
        assert {k for k, r in review.items() if r['expected'] and not r['actual']} == {
            'standard/review-local-alias', 'beta/review-local-alias'}
        projection = runs['projection']
        assert {k: v['expected'] for k, v in projection.items()} == {
            row['key']: row['valid'] for row, *_ in CASES['cases'](tag) if '/input-' in row['key']}
        assert len(projection) == 40
        assert sum(r['actual'] and not r['expected'] for r in projection.values()) == 8
        assert sum(r['expected'] and not r['actual'] for r in projection.values()) == 10
        web = runs['oldweb']
        assert {k: v['expected'] for k, v in web.items()} == {
            row['key']: row['valid'] for row, *_ in CASES['cases'](tag) if '/web-' in row['key']}
        missing = []
        if tag in ('python-2.8.1', 'python-2.33.0'):
            missing += ['incomplete', 'search', 'queries']
        if tag == 'python-2.8.1':
            missing += ['open', 'null', 'find']
        assert len(web) == 38
        assert {k for k,r in web.items() if r['actual'] != r['expected']} == {
            route+'/web-'+name for route in ('standard', 'beta') for name in missing}
        for mode in ('sync','async'):
            check_mode(tag, runs['old'], runs['new'], runs['examples'], mode)
    print('Compact Python: 96 false accepts corrected, 904 next inputs (40 Thor replays), '
          '2768 stopped, 12 workload 401s, 112 guide checks, 4 x 20 unit tests.')


if __name__ == '__main__':
    main()

"""Check two native CPU builds, cursor reads and both storage transitions. No model or network access."""
import base64
from copy import deepcopy
from hashlib import sha256
from collections import Counter
import gzip
import json
from pathlib import Path
import sys

here = Path(__file__).resolve().parent
sys.path.insert(0, str(here.parents[2]))
from tools.serve_audit.creation_recovery_matrix import bound_record
from tools.serve_audit.file_receipt_handoff import review


def check(observed):
    lease = json.loads((here/'lease.json').read_bytes())
    assert lease['command'] == ['python3', '-IB', f'docs/evidence/{here.name}/driver.py', 'cold']
    assert lease['status'] == 'COMPLETED' and lease['child_returncode'] == 0
    assert lease['compute_backend'] == 'nvml' and not lease['external_lease']
    assert lease['nvml_session']['status'] == 'OK' and lease['nvml_session']['worker_reaped']
    assert lease['nvml_session']['completed_queries'] > 0
    queries = [json.loads(line) for line in (here/'nvml-queries.jsonl').read_text().splitlines()]
    assert len(queries) == lease['nvml_session']['completed_queries']
    assert all(q['status'] == 'OK' and q['pids'] == [] for q in queries)
    assert observed['model_starts'] == observed['distinct_packages'] == 0
    source = observed['receipt_format_source']
    assert source == 'serve-file-recovery-20261217'
    build = bound_record(here.parent, source, 'build.json.gz')
    new_source = 'serve-file-list-memory-20261217'
    current = bound_record(here.parent, new_source, 'native.json')
    new = json.loads((here/'host-link.json').read_bytes())
    old = build['links']['host']
    assert current['prior'] == build['native']['engine']
    assert new['engine'] == current['engine'] and new['source_manifest'] == current['source_manifest']
    assert new['linked'] == old['linked'] | {'libq4t_server.a': current['server']}
    assert new['binary'] != old['binary'] and new['linked'] != old['linked']
    assert new['sources'].keys() == old['sources'].keys()
    assert all(sha256((here.parents[2]/k).read_bytes()).hexdigest() == v for k, v in new['sources'].items())
    assert observed['binaries'] == {'prior': old['binary'], 'host': new['binary'],
                                    'q4t-ingress': build['ingress']['binary']}
    assert 'warning:' not in (here/'build.log').read_text()
    assert new['binary'] in (here/'build.log').read_text()
    thor = bound_record(here.parent, source, 'observation.json.gz')
    capabilities = json.loads(base64.b64decode(thor['base64']['capabilities.wire']))
    stages, stores = observed['stages'], observed['stores']
    states = review(stages)
    assert len(stores) == len({s['backend_pid'] for s in stores}) == len({s['ingress_pid'] for s in stores}) == 3
    assert [len(s['requests']) for s in stages] == [3, 15, 15]
    assert Counter(r['status'] for s in stages for r in s['requests']) == {200: 20, 409: 13}
    files, uploads = {}, set()
    for i, (state, store, stage) in enumerate(zip(states, stores, stages, strict=True)):
        assert store['backend_exit'] == store['ingress_exit'] == 0
        assert stage['receipts'] == {k: capabilities[k]['creation_receipt'] for k in ('files', 'uploads')}
        if 'created' in state:
            files[state['created']['file']['id']] = state['created']['file']
            uploads.add(state['created']['upload']['id'])
        if 'finished' in state:
            files[state['finished']['file']['id']] = state['finished']['file']
        assert store['files'] == sorted(files) and store['uploads'] == sorted(uploads)
        assert store['receipts'] == [3, 6, 6][i]
        pins = observed['binaries']
        assert store['loaded'] == [pins[('prior', 'host', 'prior')[i]], pins['q4t-ingress']]
        assert len(store['reads']) == [2, 3, 3][i]
        expected = sorted(files.values(), key=lambda row: (row['created_at'], row['id']))
        path = '/v1/files?limit=2&order=asc'
        cursor = ''
        for j, row in enumerate(store['reads']):
            assert row['status'] == 200
            peer = j == len(store['reads']) - 1
            assert row['tenant'] == ('beta' if peer else 'alpha')
            assert row['path'] == path + ('' if peer or not cursor else '&after='+cursor)
            batch = [] if peer else expected[2*j:2*j+2]
            cursor = batch[-1]['id'] if batch else ''
            assert row['page'] == dict(object='list', data=batch,
                has_more=(not peer and 2*j+2 < len(expected)),
                first_id=batch[0]['id'] if batch else '', last_id=cursor)
    assert sum(len(s['reads']) for s in stores) == 8


def verify():
    assert __debug__
    report = json.loads(gzip.decompress((here/'review.json.gz').read_bytes()))
    assert report['source_commit'] == (here/'base.txt').read_text().strip()
    assert report['source_delta']['base_commit'] == '389545e93ecaf46113274932813be566398f22e1'
    impact = report['impact']
    assert len(report['receipts']) == 15 and len(impact['unchanged_receipts']) == 6
    assert len(impact['changed_input_receipts']) == 9 and not impact['changed_artifact_receipts']
    assert {k: len(v) for k, v in impact['source_inputs'].items()} == {
        'unchanged_receipt': 29, 'reference_only': 19, 'without_level_reference': 1}
    assert impact['source_inputs']['without_level_reference'] == ['docs/serve-master-goals-v2.json']
    observed = json.loads(gzip.decompress((here/'observations.json.gz').read_bytes()))
    check(observed)
    for case in ('same', 'rollback', 'foreign', 'cursor', 'duplicate', 'missing', 'more', 'retry'):
        altered = deepcopy(observed)
        old, new, back = altered['stores']
        if case == 'same':
            new['loaded'] = old['loaded']
        elif case == 'rollback':
            back['loaded'] = new['loaded']
        elif case == 'foreign':
            new['reads'][-1]['page'] = new['reads'][0]['page']
        elif case == 'cursor':
            back['reads'][1]['path'] = back['reads'][0]['path']
        elif case == 'duplicate':
            back['reads'][1]['page'] = back['reads'][0]['page']
        elif case == 'missing':
            del back['reads'][1]
        elif case == 'more':
            new['reads'][0]['page']['has_more'] = False
        elif case == 'retry':
            request = next(r for r in altered['stages'][1]['requests'] if r['status'] == 409)
            request['retry'] = 'true'
        try:
            check(altered)
        except (AssertionError, ValueError):
            continue
        raise AssertionError('Undetected change: '+case)
    print('Two CPU builds, three starts, 41 TLS calls, six receipts and eight rejected mutations')


if __name__ == '__main__':
    verify()

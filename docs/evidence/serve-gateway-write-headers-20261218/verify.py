"""Recheck route coverage and observed gateway headers without starting a service."""
from collections import Counter
import gzip
import hashlib
import json
from pathlib import Path
import re
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT))
from tools.serve_gateway import gateway


def read(path):
    data = path.read_bytes()
    return json.loads(gzip.decompress(data) if path.suffix == '.gz' else data)


def tests(report):
    logs = report['suites']
    assert logs['check----check.log'] == ''
    inventory = json.loads(logs['check----self-check.log'])
    assert inventory['inventory_current'] and not inventory['errors']
    assert inventory['mutation_checks'] == 41
    assert len(logs) == len(report['commands']) == 9
    total = 0
    for command in report['commands']:
        path = Path(command[-1])
        log = logs[f'check-{path.parent.name}-{path.name}.log']
        if path.suffix == '.py':
            assert log.rstrip().endswith('OK')
            total += int(re.search(r'Ran (\d+) tests', log)[1])
    assert total == 114
    for name in ('native', 'nginx'):
        assert re.search(f'test_{name}_write_headers .* ok$', logs['check-serve_gateway-test_gateway.py.log'], re.M)
    assert 'Ran 6 tests' in report['extra'] and report['extra'].rstrip().endswith('OK')


def routes(maps):
    assert hashlib.sha256(gateway.route_map().encode()).hexdigest() == maps['lanes']
    assert maps['after'] == gateway.retry_maps()
    assert maps['after'] != maps['before']
    expected = {'Idempotency-Key': {('post', path) for path in gateway.KEY_POSTS},
                'X-Stainless-Retry-Count': {('post', path) for path in gateway.RETRY_POSTS} |
                                          {('delete', path) for path in gateway.RETRY_DELETES}}
    assert [len(entries) for entries in expected.values()] == [15, 19]
    assert len(set.union(*expected.values())) == 20
    for name in ('serve-openapi-v1.json', 'serve-openapi-bundle-v1.json'):
        seen = {k: set() for k in expected}
        for path, operations in read(ROOT/'docs'/name)['paths'].items():
            for method, operation in operations.items():
                for entry in operation.get('parameters', []):
                    field = entry['name']
                    if field not in seen:
                        continue
                    assert entry['in'] == 'header' and not entry['required']
                    assert (method, path) not in seen[field]
                    seen[field].add((method, path))
                    if field == 'X-Stainless-Retry-Count':
                        assert entry['schema'] == dict(type='integer', minimum=0, maximum=4294967295)
                        assert operation['responses']['409']['headers']['X-Should-Retry']['schema']['enum'] == ['false']
        assert seen == expected


def forwarding(device, report):
    prior = HERE.parent/'serve-agent-session-retry-20261218'
    source = 'tools/serve_gateway/gateway.py'
    old, new, native = [report['transport'][key] for key in ('before', 'after', 'native')]
    assert all(r['cleanup'] for r in (old, new, native))
    assert old['source'] == native['source'] == read(prior/'change-validation.json')['inputs'][source]
    assert new['source'] == hashlib.sha256((ROOT/source).read_bytes()).hexdigest()
    assert old['binary'] == new['binary'] == device['optional']
    ingress = read(prior/'ingress.json.gz')
    assert native['binary'] == device['native'] == ingress['binary']
    inputs = {p: d for obj in ingress['objects'].values() for p, d in obj['inputs'].items()}
    assert len(inputs) == 91 and all(hashlib.sha256((ROOT/p).read_bytes()).hexdigest() == d
                                     for p, d in inputs.items())
    assert device['arch'] == 'aarch64' and 'Thor' in device['model']
    assert device['revision'] == 794 and device['desired'] == 'STOPPED'
    assert device['real_gateway_cpu_peers'] and not device['model_starts'] and not device['active_fixture_children']
    assert new['rows'] == native['rows'] and len(new['rows']) == 33
    assert Counter(v['stage'] for v in new['rows']) == dict(both=17, count=7, key=1, none=8)
    fields = dict(count={'X-Stainless-Retry-Count': ['2']}, key={'Idempotency-Key': ['test-receipt']}, none={})
    fields['both'] = fields['count'] | fields['key']
    changed = set()
    for a,b in zip(old['rows'], new['rows'], strict=True):
        path, method = b['path'], b['method']
        assert b['received'] == [dict(method=method,path=path,fields=fields[b['stage']])]
        assert b['status'] == 409 and b['retry'] == ['false']
        if a != b:
            assert a == dict(b,received=[dict(method=method,path=path,fields={})])
            changed.add((method,path))
    assert len(changed) == 15
    assert {(m,p.split('?')[0]) for m,p in changed} == {
        ('POST','/v1/batches'), ('POST','/v1/files'), ('POST','/v1/uploads'),
        ('POST','/v1/uploads/upload_a/parts'), ('POST','/v1/evals'),
        ('POST','/v1/evals/eval_one'), ('POST','/v1/evals/eval_one/runs'),
        ('DELETE','/v1/chat/completions/chatcmpl-a'), ('DELETE','/v1/conversations/conv_a'),
        ('DELETE','/v1/conversations/conv_a/items/item_a')}
    assert report['malformed'] == dict(native=[400]*8, optional=[400]*8)
    assert report['rejection_log'].splitlines() == [f'{name} {[400]*8} 0' for name in ('native','optional')]


if __name__ == '__main__':
    report = read(HERE/'reports.json.gz')
    tests(report)
    routes(report['maps'])
    forwarding(read(HERE/'thor.json'), report)
    print('Verified 20 declared operations, 33 transport comparisons, 16 pre-dispatch rejections.')

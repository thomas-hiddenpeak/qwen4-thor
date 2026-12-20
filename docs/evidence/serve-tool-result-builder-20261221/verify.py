"""Audit recorded client work offline or regenerate it with the pinned SDKs."""
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import gzip
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(HERE))
from cases import cases
from review import samples, verify as verify_review

VERSIONS = ('python-2.8.1','python-2.33.0','python-3.42.1','python-3.55.1','node-6.34.0','node-7.47.0')
PRIOR = HERE.parent / 'serve-response-stream-end-20261221'
DATA = HERE / 'observed.json.gz'


def receipts():
    old, new = [json.loads((d/'readback.json').read_bytes()) for d in (PRIOR, HERE)]
    assert old['final_archive_sha256'] == new['previous_archive_sha256'] != new['final_archive_sha256']
    assert old['files'].keys() == new['files'].keys() and len(new['files']) == 8
    assert sorted(k for k, v in new['files'].items() if old['files'][k] != v) == new['changed'] == [
        'tools/serve_responses/stream_client.' + ext for ext in ('d.mts','mjs','py')]
    return dict(old=old, new=new)


def collect(sdk, work, rows):
    sample = json.dumps(rows).encode()
    def test(key):
        branch, version = key
        root = work/branch
        cmd = ([sdk[version], '-IB', HERE/'client.py', root] if version.startswith('python-')
               else ['node', HERE/'client.mjs', root, sdk[version]])
        return json.loads(subprocess.check_output(cmd, input=sample, timeout=90))

    result = {}
    for label, pack in receipts().items():
        for file, expected in pack['files'].items():
            assert sha256((work/label/file).read_bytes()).hexdigest() == expected
            if label == 'new':
                assert sha256((ROOT/file).read_bytes()).hexdigest() == expected
    keys = [(branch, v) for branch in ('old','new') for v in VERSIONS]
    with ThreadPoolExecutor(max_workers=3) as pool:
        for (branch,v), run in zip(keys, pool.map(test, keys), strict=True):
            result.setdefault(branch, {})[v] = run
    return result


def paths(case, beta):
    rid = case['resource']['id']
    suffix = '?beta=true' if beta else ''
    trace = [['GET', '/v1/responses/' + rid + suffix, None]] if case['get'] else []
    if (items := case['expected']) is not None:
        if case.get('conversation'):
            trace.append(['POST', '/v1/conversations/' + case['conversation'] + '/items', {'items':items}])
        else:
            trace.append(['POST', '/v1/responses' + suffix,
                          dict(model='qwen3.8-flash-next', input=items, previous_response_id=rid)])
    return trace


def bodies(rows):
    return [(name, 'conversation_items_create' if row.get('conversation') else 'responses', paths(row, False)[-1][2])
            for name, row in rows.items() if row['expected']]


def verify(receipt, rows):
    assert receipt['archives'] == {k:v['final_archive_sha256'] for k,v in receipts().items()}
    assert receipt['bodies'] == [list(t) for t in bodies(rows)]
    counts = Counter()
    for version in VERSIONS:
        before, after = (receipt[branch][version] for branch in ('old','new'))
        assert before['version'] == after['version'] == version.split('-')[1]
        for client in (('sync','asynchronous') if version.startswith('python-') else ('node',)):
            assert before[client].keys() == after[client].keys() and len(after[client]) == 70
            for k,row in rows.items():
                for beta in ((False,) if row.get('conversation') else (False,True)):
                    tag = ('beta-' if beta else 'standard-') + k
                    goal = paths(row, beta)
                    status = 'built' if row['expected'] else ('read' if k=='missing-echo' else 'build')
                    assert after[client][tag] == [status, row['expected'], goal], (version,client,tag)
                    control, identities, calls = before[client][tag]
                    assert calls == [r for r in goal if r[0]=='GET']
                    assert control == ('read' if k=='missing-echo' else 'calls'), (version,client,tag)
                    if row['expected']:
                        assert set(row['results']) <= set(identities)
                    counts[status] += 1
                    counts['GET'] += int(row['get'])
    assert counts == dict(built=190, build=490, read=20, GET=260), counts
    print('Paired SDK cases', sum(counts.values())-counts['GET'], dict(counts))
    print('Distinct validated input bodies', len(receipt['bodies']))


if __name__ == '__main__':
    rows = cases()
    if len(sys.argv) == 3:
        sys.path.insert(0, str(ROOT))
        from tools.serve_protocol.check_contract import load_validators
        validators = load_validators()
        for name, route, body in bodies(rows):
            validators[route].validate(body)
        for name,(req, *_) in samples().items():
            if name.startswith('input-'):
                assert validators['responses'].is_valid(req) == (not name.startswith('input-null-'))
        data = collect(json.loads(Path(sys.argv[1]).read_bytes()), Path(sys.argv[2]), rows)
        data['bodies'] = [list(t) for t in bodies(rows)]
        data['archives'] = {k:v['final_archive_sha256'] for k,v in receipts().items()}
        verify(data, rows)
        DATA.write_bytes(gzip.compress(json.dumps(data, sort_keys=True).encode(), mtime=0))
    else:
        verify(json.load(gzip.open(DATA)), rows)
        verify_review()

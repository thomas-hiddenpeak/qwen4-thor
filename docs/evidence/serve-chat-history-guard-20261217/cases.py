"""Replay real detail IDs and pages. Mutate headers to model older intermediaries."""
import gzip
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = next(p for p in HERE.parents if (p/'.git').exists())


def cases():
    wire = json.loads(gzip.decompress((HERE/'wire.json.gz').read_bytes()))
    rows = {r['name']: r for r in json.load(gzip.open(HERE/'requests.json.gz'))}
    denied = json.load(gzip.open(ROOT/'docs/evidence/serve-dense-chat-page-20261217/wire.json.gz'))['denied.wire']
    assert json.loads(denied)['error']['code'] == 'chat_page_memory_exhausted'
    cid = json.loads(wire['create-a.wire'])['id']
    a, b = [rows['detail-'+n]['history'][0] for n in ('a', 'b')]
    assert a != b
    tests = {}

    def add(name, target, labels, outcome, *, pressure=False, header=None):
        steps = []
        query = dict(order='asc', limit='1', q4t_history_id=target)
        if pressure:
            steps.append(dict(query=dict(query, limit='2'), status=503, body=denied,
                              headers={'content-type': 'application/json'}))
        for i, label in enumerate(labels):
            headers = {'content-type': 'application/json'}
            if label == 'stale':
                key = 'stale-messages'
                headers['x-should-retry'] = 'false'
            else:
                key = ('last-' if i else 'first-') + label
                tag = rows[key]['history'][0] if header is None else header
                if tag:
                    headers['x-q4t-chat-history'] = tag
            body = wire[key+'.wire']
            steps.append(dict(query=dict(query), status=rows[key]['status'], body=body, headers=headers))
            if not i and label != 'stale':
                query['after'] = json.loads(body)['last_id']
        expected = json.loads(wire['create-'+labels[0]+'.request'])['messages'] if outcome == 'ok' else None
        tests[name] = dict(id=cid, expected=target, count=2, size=2 if pressure else 1, strict=False,
                           steps=steps, original=expected, outcome=outcome, shrink=pressure)

    add('original', a, ['a','a'], 'ok')
    add('replacement', b, ['b','b'], 'ok')
    add('old-first', a, ['b'], 'invalid')
    add('old-next', a, ['a','b'], 'invalid')
    add('untagged-first', a, ['a'], 'invalid', header='')
    add('joined', a, ['a'], 'invalid', header=a+', '+a)
    add('server-reject', a, ['stale'], '409')
    add('server-reject-later', a, ['a','stale'], '409')
    add('shrink', b, ['b','b'], 'ok', pressure=True)
    add('shrink-wrong', a, ['b'], 'invalid', pressure=True)
    add('shrink-rejected', a, ['stale'], '409', pressure=True)
    add('noncanonical', '0'*31+'X', [], 'invalid')
    return tests

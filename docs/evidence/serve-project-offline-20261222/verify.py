"""Check the complete offline matrix without opening an operation or SDK."""
import gzip
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
PY = ('2.8.1', '2.33.0', '3.42.1', '3.55.1')
NODES = ('6.34.0', '7.47.0')
STATES = ('final', 'identity', 'damaged', 'tip', 'poll', 'repair', 'key', 'call-id')


def expected(state, omit, fixed, actor, revision, version):
    result, sent, changed = 'lookup_invalid', [], False
    if not fixed and omit:
        result = 'lookup_failed' if actor == 'node' else 'required'
    elif state == 'final':
        result = revision
    elif state == 'tip':
        result = 'lookup_unresolved' if fixed else revision
        changed = not fixed
    elif fixed and state in ('poll', 'repair', 'key', 'call-id'):
        result = 'lookup_no_proof'
    elif not fixed and state in ('poll', 'repair'):
        result, sent, changed = 'attempt', ['GET'], state == 'repair'
    return dict(result=result, sent=sent, changed=changed, version=version)


def verify(name):
    fixed = name == 'after'
    data = json.loads(gzip.decompress((HERE / (name + '.json.gz')).read_bytes()))
    assert data.keys() == {'python-' + py for py in PY}
    count = sent = changed = 0
    for i, py in enumerate(PY):
        routes = data['python-' + py]
        assert routes.keys() == {'ordinary', 'beta'}
        actors = ['sync', 'async'] + (['node'] if i < 2 else [])
        for route, revision in (('ordinary', 792), ('beta', 794)):
            row = routes[route]
            assert row['initial'] == dict(sends=['call', 'answer'], result=revision, version=py)
            assert row['restored'] == dict(sends=['get'], result=revision, version=py)
            assert len(row['cases']) == len(actors) * len(STATES) * 2
            for actor in actors:
                version = NODES[i] if actor == 'node' else py
                for state in STATES:
                    for opt in ('omit', 'null'):
                        key = '/'.join((actor, state, opt))
                        item = row['cases'][key]
                        want = expected(state, opt == 'omit', fixed, actor, revision, version)
                        assert json.dumps(item, sort_keys=True) == json.dumps(want, sort_keys=True), (py, route, key)
                        count += 1
                        sent += len(item['sent'])
                        changed += item['changed']
    assert (count, sent, changed) == ((320, 0, 0) if fixed else (320, 40, 40))


if __name__ == '__main__':
    if not __debug__:
        raise SystemExit('Enable assertions')
    verify('before')
    verify('after')
    print('320 pairs, 0 offline attempts, 0 file changes, 8 explicit recoveries')

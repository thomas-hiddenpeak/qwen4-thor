"""Reconcile the two Thor runs without SDKs, network access or active tasks."""
from collections import Counter
import gzip
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
VERSIONS = ('2.8.1','2.33.0','3.42.1','3.55.1')


def check(name, fixed):
    record = json.loads(gzip.decompress((HERE/name).read_bytes()))
    assert record.keys() == {'python-'+v for v in VERSIONS}
    totals = Counter()
    for i, py in enumerate(VERSIONS):
        node = ('6.34.0','7.47.0')[i%2]
        group = record['python-'+py]
        assert len(group)==4
        for beta in (False,True):
            structured = bool(i//2) != beta
            revision = 794 if structured else 792
            for asynchronous in (False,True):
                node_first = bool(i%2) != asynchronous
                mode = 'async' if asynchronous else 'sync'
                key = '/'.join(('node-'+mode if node_first else mode+'-node',
                                'beta' if beta else 'ordinary','json' if structured else 'text'))
                first, second = (node,py) if node_first else (py,node)
                steps = group[key]
                initial = dict(methods=['call','answer'],version=first,reads=[32,16],
                               final=False,result='lookup_remote')
                valid = dict(methods=[],version=second,reads=[],final=True,result=revision)
                invalid = dict(valid,result='lookup_invalid',final=False)
                expected = {'start':initial,'missing':dict(valid,methods=['get']),
                            'offline-correct':valid,'different':invalid,
                            'offline-null':dict(invalid,final=True),
                            'null':invalid if fixed else dict(invalid,methods=['get'],final=True)}
                if fixed:
                    expected.update({'pending-conflict':invalid,'pending-correct':dict(valid,methods=['get'])})
                totals['null GETs'] += len(steps['null']['methods'])
                totals['null proofs'] += int(steps['null']['final'])
                assert json.dumps(steps,sort_keys=True)==json.dumps(expected,sort_keys=True),(py,key)
                totals['tasks'] += 1
    assert totals == {'tasks':16,'null GETs':0 if fixed else 16,'null proofs':0 if fixed else 16}
    print(name,dict(totals))


if __name__=='__main__':
    if not __debug__:
        raise SystemExit('Enable Python assertions')
    check('before.json.gz',False)
    check('after.json.gz',True)
    prior = HERE.parent/'serve-project-restore-ledger-20261222'
    assert (HERE/'versions.json').read_bytes()==(prior/'versions.json').read_bytes()
    assert json.loads((HERE/'device.json').read_bytes())==dict(
        arch='aarch64',model='NVIDIA Jetson AGX Thor Developer Kit')

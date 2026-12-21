"""Verify the version pairs, transport calls, reads, results and old directories."""
import gzip
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
PYTHON = ('2.8.1','2.33.0','3.42.1','3.55.1')


def check(name, fixed):
    saved = json.loads(gzip.decompress((HERE/name).read_bytes()))
    assert saved.keys() == {'python-'+v for v in PYTHON}
    rejected = lookups = reads = controls = 0
    for i, py in enumerate(PYTHON):
        groups = saved['python-'+py]
        node = ('6.34.0','7.47.0')[i%2]
        assert len(groups)==4
        for mode, version in (('sync','ChatClient'),('async',py)):
            node_first = bool(i//2) != (mode=='async')
            first, second = (node, version) if node_first else (version, node)
            for fmt, revision in (('text',792),('json',794)):
                key = '/'.join(('node-'+mode if node_first else mode+'-node',fmt))
                steps = groups[key]
                start = dict(version=first,methods=['tool-first','answer-first'],final=False,
                             reads=[32,16],result='lookup_invalid')
                proof = dict(version=second,methods=[],final=True,reads=[],result=revision)
                expected = dict(start=start,original=proof)
                for stage in ('interrupted','offline'):
                    for variant in ('call','refusal','arguments','prefix','split'):
                        valid = variant in ('prefix','split')
                        offline = stage=='offline'
                        if fixed and not valid:
                            row = dict(proof,result='lookup_invalid',final=offline)
                        else:
                            row = dict(proof,methods=[] if offline else ['answer-lookup'])
                        label = stage+'-'+variant
                        expected[label] = row
                        rejected += int(steps[label]['result']=='lookup_invalid')
                        controls += int(valid and steps[label]['result']==revision)
                assert json.dumps(steps,sort_keys=True)==json.dumps(expected,sort_keys=True),(py,key,steps)
                reads += sum(row['reads']==[32,16] for row in steps.values())
                lookups += sum('answer-lookup' in row['methods'] for row in steps.values())
    assert (reads,lookups,rejected,controls) == (16,32 if fixed else 80,96 if fixed else 0,64)
    print(name,reads,'reads',lookups,'answer lookups',rejected,'rejected conflicts',controls,'valid variants')


if __name__ == '__main__':
    if not __debug__:
        raise SystemExit('Enable Python assertions')
    check('before.json.gz',False)
    check('after.json.gz',True)
    expected = {}
    for direction in ('upgrade','rollback'):
        for fmt in ('text','json'):
            for stage in ('interrupted','offline'):
                calls = ['tool-first','answer-first'] + (['answer-lookup'] if stage=='interrupted' else [])
                expected['/'.join((direction,fmt,stage))] = dict(
                    revision=792,calls=calls,rejected_swapped_call=direction=='upgrade')
    assert json.loads((HERE/'compat.json').read_bytes()) == dict(
        previous_sha256='8974937d121455baaec477f1974f460326eb2b9b361cb5efe1754dd42b976859',cases=expected)
    print('8 upgrade, rollback and reopen cases')
    for name, fixed in [('first-review.json',False),('accounting.json',True)]:
        expected = {}
        for stage in ('interrupted','offline'):
            for key in ('created','scores','tier'):
                for variant in (key,key+'-prefix'):
                    valid = not fixed or variant=='tier-prefix'
                    methods = ['answer-lookup'] if valid and stage=='interrupted' else []
                    expected[stage+'-'+variant] = [792 if valid else 'lookup_invalid',methods]
        assert json.loads((HERE/name).read_bytes())==expected
        print(name,'12 checks including 2 incomplete tier controls')
    assert json.loads((HERE/'device.json').read_bytes()) == dict(
        arch='aarch64',model='NVIDIA Jetson AGX Thor Developer Kit')

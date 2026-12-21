"""Check the two collections offline, including SDK versions and actual reads."""
import gzip
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
PYTHON = ('2.8.1','2.33.0','3.42.1','3.55.1')
CASES = ('refusal','empty-refusal','length','filter','partial-call','recover-refusal','malformed','remote')


def check(name, fixed):
    saved = json.loads(gzip.decompress((HERE/name).read_bytes()))
    assert saved.keys() == {'python-'+v for v in PYTHON}
    rows = decisions = lookups = reads = 0
    for i, py in enumerate(PYTHON):
        groups = saved['python-'+py]
        node = ('6.34.0','7.47.0')[i%2]
        assert len(groups) == 4
        for mode, version in (('sync','ChatClient'),('async',py)):
            node_first = bool(i//2) != (mode=='async')
            first, second = (node, version) if node_first else (version, node)
            for fmt, revision in (('text',792),('json',794)):
                key = '/'.join(('node-'+mode if node_first else mode+'-node',fmt))
                assert groups[key].keys() == set(CASES)
                for case in CASES:
                    steps = groups[key][case]
                    invalid = 'lookup_invalid'
                    code = 'lookup_refused' if 'refusal' in case else 'lookup_no_call'
                    confirm = fixed and case not in ('remote','malformed')
                    later = case == 'recover-refusal'
                    start = dict(version=first,decision=confirm and not later,methods=['tool-first'],
                                 claim=False,final=False,reads=[],result=code if confirm and not later else invalid)
                    resume = dict(start,version=second,decision=confirm,result=code if confirm else invalid,
                                  methods=[] if confirm and not later else ['tool-lookup'])
                    expected = dict(start=start,resume=resume)
                    if later:
                        expected['reopen'] = dict(resume,version=first,methods=[] if fixed else ['tool-lookup'])
                    if case == 'remote':
                        start['result'] = 'lookup_remote'
                        resume.update(methods=['tool-lookup','answer-first'],final=True,claim=True,
                                      reads=[32,16],result=revision)
                    assert json.dumps(expected,sort_keys=True)==json.dumps(steps,sort_keys=True),(py,key,case,steps)
                    decisions += int(resume['decision'])
                    lookups += sum('tool-lookup' in step['methods'] for step in steps.values())
                    reads += sum(step['reads']==[32,16] for step in steps.values())
                    rows += 1
    assert (rows,decisions,lookups,reads) == (128,96 if fixed else 0,48 if fixed else 144,16)
    print(name,rows,'tasks',decisions,'decisions',lookups,'lookups',reads,'file reads')


if __name__ == '__main__':
    if not __debug__:
        raise SystemExit('Enable Python assertions')
    check('before.json.gz',False)
    check('after.json.gz',True)
    expected = {}
    for fmt in ('text','json'):
        for finish in ('stop','length','content_filter'):
            code = 'lookup_refused' if finish=='stop' else 'lookup_no_call'
            expected[fmt+'/'+finish] = [['lookup_invalid',['tool-first']], [code,['tool-lookup']],
                                        ['lookup_unresolved',[]], [code,[]]]
    assert json.loads((HERE/'compat.json').read_bytes()) == dict(
        previous_sha256='82553d88bcdf0cd35030302d9fbbc54324b65935e6c8fd0accaa647e9e5771e4',cases=expected)
    print('6 upgrade, rollback and reopen cases')
    assert json.loads((HERE/'device.json').read_bytes()) == dict(
        arch='aarch64',model='NVIDIA Jetson AGX Thor Developer Kit')

"""Compare exact expected offsets, native validation and both delivered client projections."""
from collections import Counter
from decimal import Decimal
from hashlib import sha256
import gzip
import json
from pathlib import Path
import runpy

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
PREV = HERE.parent/'serve-stream-origin-20261222'
TAGS = ('python-2.8.1','python-2.33.0','python-3.42.1','python-3.55.1','node-6.34.0','node-7.47.0')
READS = ('plain','mixed','pages','reply','sse')


def read(p):
    return json.loads(gzip.decompress(p.read_bytes()) if p.suffix=='.gz' else p.read_bytes())


def packages():
    previous, current = [read(d/'readback.json') for d in (PREV,HERE)]
    assert current['previous_archive_sha256']==previous['final_archive_sha256']!=current['final_archive_sha256']
    assert previous['files'].keys()==current['files'].keys() and len(current['files'])==8
    assert sorted(k for k,v in current['files'].items() if previous['files'][k]!=v)==sorted(current['changed'])==[
        'tools/examples/chat_client.py',
        'tools/examples/js/chat_client.mjs',
        'tools/serve_responses/stream_client.mjs',
        'tools/serve_responses/stream_client.py']
    for p,h in current['files'].items():
        assert sha256((ROOT/p).read_bytes()).hexdigest()==h, p


def expected(source):
    msg = json.loads(source,parse_float=Decimal,parse_int=Decimal)
    content = msg['content']
    if isinstance(content,list):
        content = ''.join(p.get('text',p.get('refusal')) for p in content)
    ref = msg['annotations'][1]['url_citation']
    a,b = (ref[k] for k in ('start_index','end_index'))
    for key,val in [('start_index',a),('end_index',b)]:
        if type(val) is not Decimal or not 0<=val<=len(content) or val!=val.to_integral_value():
            return key,None
    return ('accept',[int(a),int(b)]) if a<=b else ('end_index',None)


def reference():
    data = read(HERE/'native.json')
    plan = dict(runpy.run_path(str(HERE/'cases.py'))['cases']())
    assert len(plan)==25 and data.keys()==plan.keys()
    assert sha256(json.dumps(plan).encode()).hexdigest()=='0b217af87e9bb2c57819956a3aa71c2b4a53f360dd0f48b7d92e04e7eb01572f'
    baseline = {}
    for key,row in plan.items():
        assert len(data[key])==3
        checks = {}
        for kind,status in zip(('plain','mixed','saved'),data[key]):
            field,offsets = expected(row[kind])
            assert status==('accept' if offsets is not None else 'message.annotations[1].url_citation.'+field), (key,kind,status)
            checks[kind] = offsets
        assert checks['plain']==checks['mixed']
        baseline[key] = checks
    print('native decisions',3*len(baseline))
    return baseline


def check(side,baseline):
    data = read(HERE/(side+'.json.gz'))
    assert set(data)==set(TAGS)
    totals = Counter()
    for tag in TAGS:
        py = tag.startswith('python-')
        modes = ['sync','asynchronous'] if py else ['node']
        assert set(data[tag])=={'tag',*modes} and data[tag]['tag']==tag
        for mode in modes:
            cases = data[tag][mode]
            assert cases.keys()==baseline.keys()
            for name,paths in cases.items():
                assert set(paths)==({'metadata'} if mode=='asynchronous' else {'metadata',*READS})
                for path,outcome in paths.items():
                    ref = baseline[name]['saved' if path=='pages' else 'plain']
                    lane = 'lookup' if path=='metadata' else 'reader'
                    totals[lane]+=1
                    should = ref
                    if side=='old':
                        if py and name not in ('integer','past'):
                            if ref is not None:
                                totals[lane+'_false_reject']+=1
                            should = None
                        if not py and lane=='lookup' and name in ('rounded','rounded-end','underflow','negative-tiny'):
                            assert ref is None
                            should = {'rounded':[1,3],'rounded-end':[1,5],'underflow':[0,2],'negative-tiny':[0,0]}[name]
                            totals[lane+'_false_accept']+=1
                    if should is None:
                        errors = (('Invalid recovery position','Invalid recovery HTTP response',
                                   'Stored write receipt differs from operation') if lane=='lookup' else (
                            'citation offsets outside original text','unsafe or rounded integer',
                            'invalid citation offset: start_index','invalid citation offset: end_index'))
                        assert outcome in errors, (tag,mode,name,path,outcome)
                    else:
                        assert outcome==should and all(type(v) is int for v in outcome), (tag,mode,name,path,outcome)
                        totals[lane+'_accepted']+=1
    wanted = dict(reader=750,lookup=250)
    if side=='old':
        wanted.update(reader_false_reject=144,lookup_false_reject=56,lookup_false_accept=8,
                      reader_accepted=108,lookup_accepted=32)
    else:
        wanted.update(reader_accepted=252,lookup_accepted=80)
    assert totals==wanted, totals
    print(side,totals)


if __name__=='__main__':
    if not __debug__:
        raise SystemExit('Enable Python assertions')
    packages()
    baseline = reference()
    for side in ('old','new'):
        check(side,baseline)

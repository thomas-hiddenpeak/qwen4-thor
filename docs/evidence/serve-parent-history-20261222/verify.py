"""Check the ordered-parent contract, cursor and lookup counts independently of the SDK."""
from collections import Counter
import gzip
from hashlib import sha256
import json
from pathlib import Path
import runpy

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
PREV = HERE.parent/'serve-cancel-tools-20261222'

def read(p):
    return json.loads(gzip.decompress(p.read_bytes()) if p.suffix == '.gz' else p.read_bytes())


def packages():
    previous, current = [read(d/'readback.json') for d in (PREV,HERE)]
    assert current['previous_archive_sha256'] == previous['final_archive_sha256'] != current['final_archive_sha256']
    assert previous['files'].keys()==current['files'].keys() and len(current['files'])==8
    assert sorted(k for k,v in current['files'].items() if previous['files'][k]!=v)==sorted(current['changed'])==[
        'tools/serve_responses/stream_client.d.mts','tools/serve_responses/stream_client.mjs',
        'tools/serve_responses/stream_client.py']
    for p,h in current['files'].items():
        assert sha256((ROOT/p).read_bytes()).hexdigest()==h, p


STATES = dict(original='completed',failed='failed',truncated='incomplete')
VALID = ('verified','settled','opaque','incomplete-program','reference','new','next-child')
HISTORY = {'reordered':'Unexpected or ended program in history',
           'wrong-child':'Unmatched program child result','different-owner':'Unmatched program child result'}
UNKNOWN = ('different','missing','unknown-child')
ENDED = ('ended','late-child')


def expect(key, old):
    _,state,rule,route = key.split('/')
    ok = rule in VALID or (old and not (rule in ENDED and state=='original'))
    early = not old and rule in HISTORY
    if ok:
        status = STATES[state]
    elif early:
        status = HISTORY[rule]
    elif rule=='pending':
        status = 'Program completed before child result'
    else:
        assert rule in UNKNOWN+ENDED
        status = 'Unexpected or ended program'
    committed = route=='sse' and ok
    if committed:
        position = {'new':19,'next-child':5,'unknown-child':5,'late-child':5}.get(rule,17)
    else:
        position = None if early or route=='json' else 1
    return [status,committed,position,int(route=='lookup' and not early)]


def verify():
    packages()
    plan = dict(runpy.run_path(str(HERE/'cases.py'))['cases']())
    assert sha256(json.dumps(plan).encode()).hexdigest()==(
        '249b975d46c023f2e48f51d1b4957f5d1c9189f66597bf2c815473be51cf7ce5')
    rules = (*VALID,*HISTORY,*UNKNOWN,*ENDED,'pending')
    assert set(plan)=={'/'.join((k,s,r)) for k in ('conversation','previous_response_id') for s in STATES for r in rules}
    keys = {k+'/'+t for k in plan for t in ('json','sse','lookup')}
    old,new = [read(HERE/(s+'.json.gz')) for s in ('old','new')]
    tags = {'python-2.8.1','python-2.33.0','python-3.42.1','python-3.55.1','node-6.34.0','node-7.47.0'}
    assert old.keys()==new.keys()==tags
    totals = Counter()
    for tag in tags:
        modes = {'node'} if tag.startswith('node-') else {'sync','asynchronous'}
        assert old[tag]['tag']==new[tag]['tag']==tag
        assert old[tag].keys()==new[tag].keys()==modes|{'tag'}
        for mode in modes:
            prior,now = old[tag][mode],new[tag][mode]
            assert prior.keys()==now.keys()==keys
            for k,row in now.items():
                assert json.dumps(prior[k])==json.dumps(expect(k,True)), (tag,mode,k,prior[k])
                assert json.dumps(row)==json.dumps(expect(k,False)), (tag,mode,k,row)
                accepted = row[0] in STATES.values()
                totals['valid' if accepted else 'rejected'] += 1
                totals['new_rejections'] += int(not accepted and prior[k][0] in STATES.values())
                totals['lookups'] += row[-1]
                totals['committed'] += int(row[1])
    assert totals==dict(valid=1260,rejected=1620,new_rejections=1500,lookups=780,committed=420)
    adjacent = runpy.run_path(str(HERE/'regression.py'))['baseline']()
    assert read(HERE/'regression.json.gz')==adjacent
    sizes = {k:sum(len(r) for data in batch.values() for mode,r in data.items() if mode!='tag')
             for k,batch in adjacent.items()}
    assert sizes==dict(cancel=320,answers=820)
    print(dict(totals),sizes)


if __name__=='__main__':
    if not __debug__:
        raise SystemExit('Enable Python assertions')
    verify()

"""Check the dispatch contract, cursor and lookup counts independently of the SDK."""
from collections import Counter
import gzip
from hashlib import sha256
import json
from pathlib import Path
import runpy

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
PREV = HERE.parent/'serve-parent-history-20261222'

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


READ = {
    **{k:'Invalid or mismatched original program dispatch' for k in ('seal','dispatch-id','duplicate','old-arguments')},
    'echo':'Invalid original program response',
    'old-result':'Tool result differs from declaration',
    'current-arguments':'Function arguments differ from declaration',
    'current-name':'Missing original program declaration',
}
ASSEMBLE = {'wrong-value':'Tool result differs from declaration',
            'no-proof':'Missing original program declaration',
            'already-confirmed':'Unknown, repeated or unfinished tool result'}
SUBMIT = ('submitted-value','submitted-parent','leaked')


def expect(key, old):
    _,state,rule,route = key.split('/')
    early = False
    if old and state=='original':
        status = 'assemble: '+ASSEMBLE['no-proof']
    elif not old and rule in READ:
        status = 'read: '+READ[rule]
        early = rule not in ('current-arguments','current-name')
    elif state!='original':
        status = dict(failed='failed',truncated='incomplete')[state]
    elif rule in ASSEMBLE:
        status = 'assemble: '+ASSEMBLE[rule]
    elif rule in SUBMIT:
        status = 'verify: Tool submission differs from the original calls'
    else:
        assert rule in ('resolved','current-replaced')
        status = 'verified'
    final = route=='sse' and not status.startswith('read:')
    position = None if route=='json' or early else 5 if final else 1
    return [status,final,position,int(route=='lookup' and not early)]


def verify():
    packages()
    plan = dict(runpy.run_path(str(HERE/'cases.py'))['cases']())
    assert len(plan)==44
    assert sha256(json.dumps(plan).encode()).hexdigest()=='c55ac943218bb8dedf1d45079ab396e4043cf1375906dfa9b3d9482174f169a5'
    keys = {name+'/'+route for name in plan for route in ('json','sse','lookup')}
    tags = set(runpy.run_path(str(HERE/'collect.py'))['TAGS'])
    for side in ('old','new'):
        old = side=='old'
        runs = read(HERE/(side+'.json.gz'))
        assert runs.keys()==tags
        totals = Counter()
        for tag,row in runs.items():
            modes = {'node'} if tag.startswith('node') else {'sync','asynchronous'}
            assert row['tag']==tag and row.keys()==modes|{'tag'}
            for mode in modes:
                assert row[mode].keys()==keys
                for key,probe in row[mode].items():
                    assert json.dumps(probe)==json.dumps(expect(key,old)), (tag,mode,key,probe)
                    totals[probe[0].partition(':')[0]] += 1
                    totals['terminal'] += int(probe[1])
                    totals['lookups'] += probe[3]
        assert totals==(dict(assemble=960,failed=180,incomplete=180,terminal=440,lookups=440) if old else
                        dict(read=720,assemble=180,verify=180,verified=120,failed=60,incomplete=60,terminal=200,lookups=280))
        print(side,dict(totals))
    assert read(HERE/'adjacent.json.gz')==read(PREV/'new.json.gz')
    runpy.run_path(str(HERE/'sheet.py'))['check'](read(HERE/'sheets.json'))
    print('adjacent parent checks and private capture observations matched')


if __name__=='__main__':
    if not __debug__:
        raise SystemExit('Enable Python assertions')
    verify()

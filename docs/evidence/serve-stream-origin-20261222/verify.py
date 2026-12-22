"""Verify the stream status, trusted ID, request count and public cursor for each SDK reply."""
from collections import Counter
import gzip
from hashlib import sha256
import json
from pathlib import Path
import runpy

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
PREV = HERE.parent/'serve-pending-ledger-20261222'

def read(p):
    return json.loads(gzip.decompress(p.read_bytes()) if p.suffix == '.gz' else p.read_bytes())


def packages():
    previous, current = [read(d/'readback.json') for d in (PREV,HERE)]
    assert current['previous_archive_sha256'] == previous['final_archive_sha256'] != current['final_archive_sha256']
    assert previous['files'].keys()==current['files'].keys() and len(current['files'])==8
    assert sorted(k for k,v in current['files'].items() if previous['files'][k]!=v)==sorted(current['changed'])==[
        'tools/serve_responses/stream_client.mjs',
        'tools/serve_responses/stream_client.py']
    for p,h in current['files'].items():
        assert sha256((ROOT/p).read_bytes()).hexdigest()==h, p


TAGS = ('python-2.8.1','python-2.33.0','python-3.42.1','python-3.55.1','node-6.34.0','node-7.47.0')
PREVIOUS = 'Response reuses its previous response ID'
MISMATCH = 'Invalid or mismatched original program dispatch'
DISPATCH = 'Reused original program response ID'
EOF = 'Stream ended before a terminal response'


def expected(name, row, old, mode):
    parent,rule,method,route = name.split('/')
    prior = parent=='previous_response_id'
    assert row['method']==method and (route=='beta')==row['beta']
    rid = row['id']
    request = row['request']
    earlier = (request[parent] if prior else
               row['history']['program_dispatches'][0]['response_id'])
    assert request['stream'] and row['events'][0]['sequence_number']==int(method=='resume')
    assert (rid==earlier)==rule.startswith('alias')
    post = method in ('lookup','known')
    methods = ['POST' if post else 'GET']
    outcome = 'completed'
    trusted = rid
    if rule=='change':
        outcome = 'Response ID changed in stream'
    elif rule=='cut':
        outcome = EOF
    elif rule=='other-observed':
        assert row['observed'][parent]==('resp_other' if prior else dict(id='conv_other'))
        assert rid!='resp_other' and request[parent] not in ('resp_other','conv_other')
        outcome = 'Replay changed response identity' if old else 'Response context differs from request'
        if not old:
            methods = []
    elif rule=='bad-observed':
        assert row['observed']['previous_response_id']==rid
        outcome = 'Replay changed response identity' if old else PREVIOUS
        if not old:
            methods = []
    elif rule.startswith('alias'):
        if not old:
            outcome = PREVIOUS if prior else DISPATCH if method=='lookup' else MISMATCH
            if method=='lookup':
                trusted = None
            else:
                methods = []
        elif not prior and method!='lookup':
            outcome = MISMATCH
        elif rule=='alias-cut':
            outcome = EOF
        elif not prior:
            outcome = DISPATCH
        elif post:
            outcome = 'Stored response reuses its previous response ID'
            # Node performed this final check outside its progress handler.
            # Only Python restored the old cursor ID after this rejection.
            if method=='lookup' and mode=='node':
                trusted = None
    else:
        assert rule in ('clean','observed')
    # A replay is independent of the supplied cursor. A suffix only records
    # verified changes to the original position.
    pos = 0
    if method=='resume':
        if outcome=='completed':
            pos = 5
        elif outcome==EOF:
            pos = 1
    saved = None if post else [rid,pos,pos==5]
    return [methods,[outcome,trusted],saved]


def check(side):
    data = read(HERE/(side+'.json.gz'))
    assert set(data)==set(TAGS)
    plan = dict(runpy.run_path(str(HERE/'cases.py'))['cases']())
    assert len(plan)==92
    assert sha256(json.dumps(plan).encode()).hexdigest()=='b233ab093382b05670061b6a568ad44904162b90d097d3f2ad13381882913a39'
    totals = Counter(local=0)
    old = side=='old'
    for tag in TAGS:
        modes = ['node'] if tag.startswith('node-') else ['sync','asynchronous']
        assert set(data[tag])=={'tag',*modes} and data[tag]['tag']==tag
        for mode in modes:
            rows = data[tag][mode]
            assert rows.keys()==plan.keys()
            for name,row in plan.items():
                want = expected(name,row,old,mode)
                assert rows[name]==want,(tag,mode,name,rows[name],want)
                sent,result,saved = rows[name]
                totals[sent[0] if sent else 'local'] += 1
                totals['completed'] += int(result[0]=='completed')
                totals['withheld'] += int(result[1] is None)
                totals['advanced'] += int(bool(saved and saved[1]))
    wanted = (dict(POST=400,GET=520,local=0,completed=240,withheld=4,advanced=120) if old else
              dict(POST=320,GET=280,local=320,completed=200,withheld=80,advanced=80))
    assert totals==wanted,totals
    print(side,totals)


def adjacent():
    before = read(PREV/'new.json.gz')
    assert before==read(HERE/'adjacent.json.gz') and set(before)==set(TAGS)
    total = sum(len(rows) for data in before.values() for k,rows in data.items() if k!='tag')
    assert total==3600
    print('unchanged JSON lookup and retrieval cases',total)


if __name__=='__main__':
    if not __debug__:
        raise SystemExit('Enable Python assertions')
    packages()
    check('old')
    check('new')
    adjacent()

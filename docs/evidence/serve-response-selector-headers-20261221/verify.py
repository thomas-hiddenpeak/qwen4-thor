"""Compare the two SDK selectors across the recorded routes, offline."""
import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import csv
import gzip
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
SOURCE = ROOT/'tools/serve_responses'
TABLES = HERE.parent/'serve-conversation-pages-20261220'
LAST = HERE.parent/'serve-vector-search-direct-20261221'
TAGS = ('python-2.8.1','python-2.33.0','python-3.42.1','python-3.55.1','node-6.34.0','node-7.47.0')
ID = 'resp_sample'
ACTIONS = {'create':('POST',''), 'recover':('POST',''), 'stream':('POST',''),
           'retrieve':('GET','/{response_id}'), 'resume':('GET','/{response_id}'),
           'cancel':('POST','/{response_id}/cancel'), 'items':('GET','/{response_id}/input_items'),
           'delete':('DELETE','/{response_id}'), 'compact':('POST','/compact'), 'count':('POST','/input_tokens')}
CAPS = {'responses':{'creation_receipt':dict(header='Idempotency-Key', requires_store=True,
    lookup_field='q4t_replay_only',lookup_value=True, recovery='retrieve_original_resource_or_stream',
    missing_receipt='stored_write_outcome_unknown')}}


def cases():
    for name, (method, suffix) in ACTIONS.items():
        for beta in (False, True):
            path = '/v1/responses'+suffix+('?beta=true' if beta else '')
            for multi in ((False,) if name in ('compact','count') else (False,True)):
                body = dict(input='query', model='q4t')
                if name=='cancel':
                    body['background'] = True
                if name in ('stream','resume'):
                    body['stream'] = True
                yield dict(name=f'{name}-{int(beta)}-{int(multi)}', action=name, body=body, id=ID,
                           method=method, template=path, target=path.format(response_id=ID),
                           beta=beta, multi=multi, capabilities=CAPS)


def collect(dirs, source):
    def run(tag):
        cmd = ([dirs[tag],'-IB',HERE/'probe.py',source] if tag.startswith('python-')
               else ['node',HERE/'probe.mjs',source,dirs[tag]])
        return json.loads(subprocess.check_output(cmd,input=json.dumps(list(cases())).encode(),timeout=75))
    with ThreadPoolExecutor(max_workers=3) as pool:
        return dict(zip(TAGS,pool.map(run,TAGS)))


def check_routes():
    def read(path):
        with path.open() as file:
            return list(csv.DictReader(file))

    guide = (LAST/'guide.csv').read_bytes()
    assert subprocess.check_output([sys.executable,'-IB','tools/serve_audit/single_attempt_guide.py'],
                                   cwd=ROOT,timeout=60) == guide
    sdk = read(TABLES/'sdk.csv')
    matrix = read(TABLES/'matrix.csv')
    assert len(sdk)==1434 and len(matrix)==4514
    cells = {(r['method'],r['template'],tag) for r in cases() for tag in TAGS}
    rows = {(r['method'],r['target'],r['sdk']):r for r in sdk if r['target'].startswith('/v1/responses')}
    counts = Counter((r['method'],r['path'],r['sdk']) for r in matrix if r['path'].startswith('/v1/responses'))
    assert set(rows)==set(counts)==cells and len(cells)==84 and counts.total()==1168
    assert sum(n for (_,path,_),n in counts.items() if path.endswith('?beta=true'))==612
    for key, row in rows.items():
        assert row['publication_revision']=='794' and row['declaration']=='exact_success'
        assert int(row['observations'])==counts[key]
    actions = {(r['method'],r['target'],r['sdk']):r for r in read(LAST/'guide.csv')
               if r['target'].startswith('/v1/responses')}
    assert len(actions)==30 and set(actions)=={k for k,r in rows.items() if r['single_attempt_only']=='yes'}
    for (method,path,tag),row in actions.items():
        assert row['automatic_retry']==row['original_result_receipt']=='no'
        assert row['direct_first_send'] and row['sdk']==tag
        if method=='DELETE':
            assert path.endswith('?beta=true') and row['get_target']==path
        else:
            assert path.split('?')[0] in ('/v1/responses/input_tokens','/v1/responses/compact')
            assert not row['get_target']
    print('84 method and SDK combinations, 1168 observations including 612 beta, 30 guide entries')


def check_records(before, after):
    counts = Counter()
    header = 'responses_multi_agent=v1'
    assert set(before)==set(after)==set(TAGS)
    for tag in TAGS:
        language, version = tag.split('-')
        python = language=='python'
        modes = ('clean','sdk','transport') if python else ('clean','sdk','headers','map','array')
        for record in (before[tag],after[tag]):
            assert record['version']==version and set(record)==({'version','sync','async_'} if python else {'version','node'})
        for binding in ('sync','async_') if python else ('node',):
            old, new = before[tag][binding], after[tag][binding]
            seen = set()
            for mode in modes:
                for row in cases():
                    key = mode+'/'+row['name']
                    assert key not in seen
                    seen.add(key)
                    action, multi = row['action'], row['multi']
                    query = [['beta','true']] if row['beta'] else []
                    if action=='resume':
                        query.extend([['starting_after','0'],['stream','true']])
                    if action=='items':
                        query.extend([['limit','20'],['order','desc']])
                    replay = action in ('recover','stream')
                    headers = [header] if multi else []
                    target = '/gateway'+row['target'].split('?')[0]
                    def trace(values):
                        return [[row['method'],target,query,values,'0',
                                 'sample' if replay else None,True if replay else None]]
                    if mode=='clean':
                        assert new[key]==old[key]==trace(headers), (tag,binding,key,new[key],old[key])
                        counts['explicit'] += 1
                        continue
                    assert new[key]==[], (tag,binding,key)
                    if action=='delete':
                        assert old[key]==[]
                        counts['prior_block'] += 1
                        continue
                    # 6.34 ignores Map defaults. The old 2.x SDK can send two
                    # copies when the header casing differs from the default.
                    if version=='6.34.0' and mode=='map':
                        expected = headers
                    elif version.startswith('2.') and mode=='sdk' and multi and action!='create':
                        expected = [header,header]
                    else:
                        expected = [header]
                    assert old[key]==trace(expected), (tag,binding,key,old[key],expected)
                    reason = ('inherited' if expected and not multi else
                              'duplicate' if len(expected)>1 else 'other_default')
                    counts[reason] += 1
            assert set(old)==set(new)==seen and len(seen)==36*len(modes)
    assert counts==dict(explicit=360,prior_block=96,inherited=414,duplicate=48,other_default=306)
    print(counts.total(), 'pairs', dict(counts))


def check_edges(sdk, source):
    records = json.loads((HERE/'edges.json').read_bytes())
    assert set(records)==set(TAGS)
    counts = Counter()
    for tag, record in records.items():
        py = tag.startswith('python-')
        modes = ['message'] if py else ['map','late','microtask']
        if tag=='python-3.55.1':
            modes.extend(['key-provider','http-provider'])
        keys = {m+'/'+a for m in ('prefix','dot') for a in ('create','cancel','delete')}
        keys.update(m+'/'+a for m in modes for a in ('cancel','retrieve','delete','items'))
        assert keys==set(record['initial'])==set(record['fixed'])
        for key in keys:
            mode, action = key.split('/')
            late = mode in ('late','microtask')
            old = ([] if late and action=='delete' else
                   [[]] if mode=='map' and tag=='node-7.47.0' else [['responses_multi_agent=v1']])
            assert record['initial'][key]==old
            assert record['fixed'][key]==([[]] if late else [])
            counts['protected' if late else 'blocked'] += 1
            if old==[['responses_multi_agent=v1']]:
                counts['original_errors'] += 1
        if sdk:
            cmd = ([sdk[tag],'-IB',HERE/'edge.py',source] if py else ['node',HERE/'edge.mjs',source,sdk[tag]])
            assert json.loads(subprocess.check_output(cmd,timeout=60))==record['fixed']
    assert counts==dict(protected=16,blocked=68,original_errors=76)
    print('84 review controls',dict(counts))


def check_sources():
    proof = json.loads((HERE/'readback.json').read_bytes())
    prior = json.loads((LAST/'readback.json').read_bytes())
    assert proof['previous_archive_sha256']==prior['final_archive_sha256']
    helpers = json.loads((HERE/'helpers.json').read_bytes())
    for path, digest in (proof['files']|helpers['current']).items():
        assert sha256((ROOT/path).read_bytes()).hexdigest()==digest, path
    assert set(proof['changed'])=={f for f in prior['files'] if proof['files'][f]!=prior['files'][f]}=={
        'tools/serve_responses/stream_client.'+ext for ext in ('py','mjs')}
    assert {f for f,h in helpers['previous'].items() if helpers['current'][f]!=h}=={
        'tools/serve_responses/write_client.'+ext for ext in ('py','mjs')}


if __name__=='__main__':
    cli = argparse.ArgumentParser()
    cli.add_argument('--sdk', type=Path)
    cli.add_argument('--source', type=Path, default=SOURCE)
    cli.add_argument('--output', type=Path)
    cli.add_argument('--prior', type=Path, help='Directory containing matching prior readers and helpers')
    args = cli.parse_args()
    if args.output:
        data = collect(json.loads(args.sdk.read_bytes()),args.source)
        with args.output.open('xb') as out:
            out.write(gzip.compress(json.dumps(data,separators=(',',':')).encode(),mtime=0))
    else:
        check_sources()
        check_routes()
        before, after = (json.load(gzip.open(HERE/f'{tag}.json.gz')) for tag in ('before','after'))
        check_records(before, after)
        check_edges(json.loads(args.sdk.read_bytes()) if args.sdk else None, args.source)
        if args.sdk:
            sdk = json.loads(args.sdk.read_bytes())
            assert collect(sdk,args.source)==after
            if args.prior:
                assert collect(sdk,args.prior)==before
            print('SDK rerun matches the recorded transports')

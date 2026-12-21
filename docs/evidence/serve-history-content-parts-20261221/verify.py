"""Verify captured typed-history reads, optional local SDK replay, and keyed recovery."""
import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import gzip
from hashlib import sha256
import json
from pathlib import Path
import runpy
import subprocess

HERE = Path(__file__).resolve().parent
PREV = HERE.parent/'serve-history-page-fields-20261221'
ARCHIVE = HERE.parent/'serve-function-media-continuation-20261221'
CASES = runpy.run_path(str(HERE/'cases.py'))
PAGES = runpy.run_path(str(PREV/'verify.py'))
KEYED = runpy.run_path(str(CASES['LEGACY']/'verify.py'))
SINGLE = PAGES['SINGLE']
TAGS = PAGES['TAGS']
FOLDERS = dict(PAGES['FOLDERS'], single=SINGLE)
read = PAGES['read']


def collect(sdk, source):
    def call(key, tag):
        folder = FOLDERS[key]
        cmd = ([sdk[tag], '-IB', folder/'probe.py', source] if tag.startswith('python-')
               else ['node', folder/'probe.mjs', source, sdk[tag]])
        return json.loads(subprocess.check_output(cmd, input=data[key], timeout=90))
    data = {key:json.dumps(CASES['rows'](key)).encode() for key in FOLDERS}
    with ThreadPoolExecutor(max_workers=3) as pool:
        tasks = {(k,t):pool.submit(call,k,t) for k in FOLDERS for t in TAGS}
        return {k:{t:tasks[k,t].result() for t in TAGS} for k in FOLDERS}


def check(data, before):
    totals = Counter()
    assert list(data) == list(FOLDERS)
    for key, clients in data.items():
        rows = CASES['rows'](key)
        assert list(clients) == list(TAGS)
        for tag, logs in clients.items():
            auth = ('key',) if tag == 'python-2.8.1' else ('key','workload')
            modes = ('node',) if tag.startswith('node-') else ('sync','async_')
            assert logs['version'] == tag.split('-')[1] and logs.keys() == {'version', *modes}
            for mode in modes:
                entries = logs[mode]
                assert len(entries) == len(rows)*len(auth)
                for row in rows:
                    path = '/gateway/v1/' + ('responses/'+row['id']+'/input_items' if key=='inputs'
                                              else 'conversations/'+row['id']+'/items')
                    if key == 'single':
                        path += '/'+row['item']
                    query = [] if key == 'single' else [['order','asc'],['limit','10']]
                    query += [['include[]', value] for value in row['include']]
                    if row['beta']:
                        query.append(['beta','true'])
                    header = 'responses_multi_agent=v1' if row['multi'] else None
                    good = row['ok'] or (before and not row['name'].endswith('omitted-tag'))
                    expected = dict(trace=[['GET',path,sorted(query),'0',header]],
                                    outcome=json.loads(row['raw']) if good else 'reject')
                    for identity in auth:
                        label = identity+'/'+row['name']
                        got = entries[label]
                        assert got == expected, (before,key,tag,mode,label,got)
                        totals['returned' if good else 'rejected'] += 1
    print('before' if before else 'after', dict(totals))
    return totals


def verify(data, pins):
    assert pins['before'] == json.loads((PREV/'helpers.json').read_bytes())['after']
    assert set(pins['after']) == set(pins['before'])
    assert all(sha256((HERE.parents[2]/name).read_bytes()).hexdigest() == digest
               for name,digest in pins['after'].items())
    assert check(data['before'], True) == dict(returned=4248, rejected=72)
    assert check(data['after'], False) == dict(returned=2196, rejected=2124)
    keyed = data['keyed']
    assert set(keyed) == set(TAGS)
    totals = Counter()
    for tag in TAGS:
        modes = ['sync','async'] if tag.startswith('python') else ['async']
        answers = [(mode,r) for mode in modes for r in CASES['keyed']()['rows']]
        for (mode,row), result in zip(answers,keyed[tag],strict=True):
            assert result[:2] == [mode,row['name']] and len(result)==4
            assert result[2] is row['expected'] and type(result[3]) is int and result[3]==1
            totals[result[2]] += 1
    assert totals == {True:780,False:40}
    print('original receipt lookups',dict(totals))


def regression(sdk, source):
    previous = read(PREV/'observed.json.gz')
    for name in ('fields','VIEWS','MEDIA'):
        assert PAGES['collect'](sdk,source,name) == previous['after' if name=='fields' else name]
    assert PAGES['PAGES']['MEDIA']['collect'](sdk,source,legacy=True) == previous['legacy']
    single = runpy.run_path(str(SINGLE/'observe.py'))
    assert single['collect'](sdk,source) == (read(SINGLE/'observed.json.gz'), read(SINGLE/'controls.json.gz'))
    print('13986 page and 5742 single traces and outcomes unchanged')


def contracts():
    engine = runpy.run_path(str(PREV/'contracts.py'))['engine']
    table = []
    for name, page in CASES['native']().items():
        if name.startswith('conversation/'):
            table.append((name, 'conversation_items', page, True))
            table.append((name, 'conversation_item', page['data'][-1], True))
        else:
            table.extend((name, rule, page, True) for rule in ('input_items_list','agent_history_input_items_list'))
    observed = engine['compare'](HERE.parents[1],table)
    assert len(table) == 78
    for name in ('project','standard','bundle'):
        assert observed[name] == [True]*len(table), (name,[t[0] for t,v in zip(table, observed[name]) if not v])
    print('78 captured or derived positive controls per contract')


def run():
    parser = argparse.ArgumentParser()
    parser.add_argument('--contract',action='store_true')
    for name in ('sdk','before','source','archive','save'):
        parser.add_argument('--'+name, type=Path)
    args = parser.parse_args()
    if args.contract:
        contracts()
    runpy.run_path(str(HERE/'metadata.py'))['check']()
    pins = json.loads((HERE/'helpers.json').read_bytes())
    if args.sdk:
        assert args.before and args.source and args.archive
        sdk = json.loads(args.sdk.read_bytes())
        for stage, path in [('before',args.before),('after',args.source)]:
            assert all(sha256((path/Path(f).name).read_bytes()).hexdigest() == h
                       for f,h in pins[stage].items())
        current = dict(before=collect(sdk,args.before), after=collect(sdk,args.source))
        receipt = json.loads((ARCHIVE/'readback.json').read_bytes())
        current['keyed'] = KEYED['collect'](args.archive,sdk,CASES['keyed'](),{'new':receipt})['new']
        if args.save:
            with args.save.open('xb') as out:
                out.write(gzip.compress(json.dumps(current,separators=(',',':')).encode(),mtime=0))
        verify(current,pins)
        assert read(args.save or HERE/'observed.json.gz') == current
        regression(sdk,args.source)
    else:
        verify(read(args.save or HERE/'observed.json.gz'), pins)


if __name__ == '__main__':
    run()

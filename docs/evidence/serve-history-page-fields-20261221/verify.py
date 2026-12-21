"""Verify SDK pages and saved traces. Network access and a model are not required."""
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
CASES = runpy.run_path(str(HERE/'cases.py'))
SINGLE = CASES['SINGLE']
VIEW = CASES['VIEWS']
PAGES = runpy.run_path(str(VIEW/'verify.py'))
TAGS = PAGES['TAGS']
FOLDERS = PAGES['FOLDERS']


def read(path):
    with gzip.open(path) as src:
        return json.load(src)


def cases(group, key):
    conversation = key == 'conversation'
    if group == 'fields':
        return CASES['cases'](conversation)
    return CASES['regression'](CASES[group], conversation)


def collect(sdk, source, group):
    def call(key, tag):
        folder = FOLDERS[key]
        cmd = ([sdk[tag], '-IB', folder/'probe.py', source] if tag.startswith('python-')
               else ['node', folder/'probe.mjs', source, sdk[tag]])
        return json.loads(subprocess.check_output(cmd, input=data[key], timeout=90))
    data = {key:json.dumps(cases(group, key)).encode() for key in FOLDERS}
    with ThreadPoolExecutor(max_workers=3) as pool:
        tasks = {(k,t):pool.submit(call,k,t) for k in FOLDERS for t in TAGS}
        return {k:{t:tasks[k,t].result() for t in TAGS} for k in FOLDERS}


def check(data, group, before=False, previous=None):
    totals = Counter()
    assert list(data) == list(FOLDERS)
    for key, clients in data.items():
        convo = key == 'conversation'
        rows = cases(group, key)
        assert list(clients) == list(TAGS)
        for tag, logs in clients.items():
            auth = ('key',) if tag == 'python-2.8.1' else ('key','workload')
            modes = ('node',) if tag.startswith('node-') else ('sync','async_')
            assert logs['version'] == tag.split('-')[1] and logs.keys() == {'version', *modes}
            for mode in modes:
                entries = logs[mode]
                assert len(entries) == len(rows)*len(auth)
                for row in rows:
                    path = '/gateway/v1/' + ('conversations/'+row['id']+'/items' if convo else
                                              'responses/'+row['id']+'/input_items')
                    query = [['order','asc'],['limit','10']]
                    query += [['include[]', value] for value in row['query']['include']]
                    if row['beta']:
                        query.append(['beta','true'])
                    if row['after']:
                        query.append(['after','cursor'])
                    header = 'responses_multi_agent=v1' if row['multi'] else None
                    good = before or row['ok']
                    expected = dict(trace=[['GET',path,sorted(query),'0',header]],
                                    outcome=json.loads(row['raw']) if good else 'reject')
                    for identity in auth:
                        label = identity+'/'+row['name']
                        got = entries[label]
                        assert got == expected, (group,key,tag,mode,label,got)
                        totals['returned' if good else 'rejected'] += 1
                        if previous is not None:
                            if row['name'].startswith('short/'):
                                original = identity+'/'+row['name'][6:]
                                old = previous[key][tag][mode][original]
                                assert got['trace'] == old['trace'] and old['outcome'] == json.loads(row['raw'])
                                totals['short'] += 1
                            else:
                                old = previous[key][tag][mode][label]
                                assert got['trace'] == old['trace']
                                if row.get('adapted'):
                                    assert isinstance(old['outcome'],dict) and old != got
                                    totals['adapted'] += 1
                                else:
                                    assert got == old
                                    totals['unchanged'] += 1
    print(group, 'before' if before else 'after', dict(totals))
    return totals


def verify(data):
    pins = json.loads((HERE/'helpers.json').read_bytes())
    assert pins['before'] == json.loads((SINGLE/'helpers.json').read_bytes())['after']
    assert set(pins['after']) == set(pins['before'])
    assert all(sha256((HERE.parents[2]/name).read_bytes()).hexdigest() == digest
               for name,digest in pins['after'].items())
    previous = read(VIEW/'observed.json.gz')
    assert check(data['before'], 'fields', True) == dict(returned=4734)
    assert check(data['after'], 'fields') == dict(returned=2412, rejected=2322)
    counts = check(data['VIEWS'], 'VIEWS', previous=previous['after'])
    counts += check(data['MEDIA'], 'MEDIA', previous=previous['regression']['after'])
    assert counts['adapted'] == counts['short'] == 180 and counts['unchanged'] == 8082
    assert data['legacy'] == previous['regression']['legacy']
    print('810 original page traces and outcomes reproduced')


def run():
    parser = argparse.ArgumentParser()
    for name in ('sdk','before','source','save'):
        parser.add_argument('--'+name, type=Path)
    args = parser.parse_args()
    if args.sdk:
        assert args.before and args.source
        sdk = json.loads(args.sdk.read_bytes())
        for stage, path in [('before',args.before),('after',args.source)]:
            expected = json.loads((HERE/'helpers.json').read_bytes())[stage]
            assert all(sha256((path/Path(f).name).read_bytes()).hexdigest() == h for f,h in expected.items())
        current = dict(before=collect(sdk,args.before,'fields'), after=collect(sdk,args.source,'fields'))
        for group in ('VIEWS','MEDIA'):
            current[group] = collect(sdk,args.source,group)
        current['legacy'] = PAGES['MEDIA']['collect'](sdk,args.source,legacy=True)
        single = runpy.run_path(str(SINGLE/'observe.py'))
        assert single['collect'](sdk,args.source) == (read(SINGLE/'observed.json.gz'), read(SINGLE/'controls.json.gz'))
        print('5742 single reads unchanged')
    if args.save:
        with args.save.open('xb') as out:
            out.write(gzip.compress(json.dumps(current,separators=(',',':')).encode(),mtime=0))
    observations = read(args.save or HERE/'observed.json.gz')
    if args.sdk:
        assert observations == current
    verify(observations)
    contract = runpy.run_path(str(HERE/'contracts.py'))
    contract['check'](json.loads((HERE/'contracts.json').read_bytes()), list(contract['corpus']()))


if __name__ == '__main__':
    run()

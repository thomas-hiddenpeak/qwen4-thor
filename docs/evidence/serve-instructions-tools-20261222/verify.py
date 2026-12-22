"""Check every SDK outcome, marked lookup count and committed event position."""
from collections import Counter
import gzip
from hashlib import sha256
import json
from pathlib import Path
import runpy

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
PREV = HERE.parent/'serve-python-raw-lookup-20261222'
OK = 'returned'
ERRORS = {
    'metadata':'Response metadata differs from original operation',
    'store':'Response flag differs from original operation',
    'background':'Response flag differs from original operation',
    'absent':'Tool call conflicts with the request',
    'catalog':'Expected empty initial tool catalog',
    'prompt':'Response prompt differs from request or stream',
    'previous':'Response context differs from request',
    'conversation':'Response context differs from request',
    'choice':'Response tool choice differs from request',
    'parallel':'Response tool limits differ from request',
    'limit':'Response tool limits differ from request',
}


def read(p):
    return json.loads(gzip.decompress(p.read_bytes()) if p.suffix == '.gz' else p.read_bytes())


def packages():
    previous, current = [read(d/'readback.json') for d in (PREV,HERE)]
    assert current['previous_archive_sha256'] == previous['final_archive_sha256'] != current['final_archive_sha256']
    assert previous['files'].keys() == current['files'].keys() and len(current['files']) == 8
    assert sorted(k for k,v in current['files'].items() if previous['files'][k] != v) == sorted(
        current['changed']) == ['tools/serve_responses/stream_client.mjs','tools/serve_responses/stream_client.py']
    for p,h in current['files'].items():
        assert sha256((ROOT/p).read_bytes()).hexdigest() == h, p


def expected(key, old):
    rule, mode, route = key.split('/')
    rule = rule.removeprefix('input-')
    valid = rule in ('declared','inherited','nullable')
    if old:
        valid |= rule in ('absent','conversation') and mode != 'lookup'
        valid |= rule in ('previous','prompt') and mode in ('calls','direct','get','keyed-json')
        valid |= rule in ('limit','catalog','background','store','metadata') and mode in ('calls','direct','live')
    message = OK if valid else ERRORS[rule]
    if rule == 'previous' and mode in ('resume','replay','lookup','keyed','live','suffix'):
        message = 'Replay changed response identity'
    blocked = rule=='catalog' and not valid
    calls = [] if route=='local' or (mode=='lookup' and blocked) else [
        'POST' if mode.startswith('keyed') else 'GET']
    terminal = valid and mode in ('live','resume','suffix')
    seq = None
    if not blocked and mode in ('live','resume','lookup','suffix'):
        seq = 29 if terminal else 1
    return [calls,message,terminal,seq]


def compare():
    plan = dict(runpy.run_path(str(HERE/'cases.py'))['cases']())
    assert len(plan) == 336 and sum(v['beta'] for v in plan.values()) == 138
    assert sha256(json.dumps(plan).encode()).hexdigest() == (
        '8bb50d1cd47a3ee6875528a68318b9118428a7a7ae895737608c73e66de8d45d')
    for name, row in plan.items():
        if row['mode'] != 'suffix':
            continue
        full = plan[name.replace('/suffix/','/resume/')]['wire']
        assert full.startswith(row['prefix']) and full.endswith(row['wire']) and row['after']==1
        for field, events in [('prefix',range(6)),('wire',range(2,30))]:
            assert [json.loads(s[6:])['sequence_number'] for s in row[field].splitlines()
                    if s.startswith('data: ')]==list(events)
    versions = runpy.run_path(str(HERE/'collect.py'))['TAGS']
    old, new = [read(HERE/(s+'.json.gz')) for s in ('old','new')]
    assert old.keys() == new.keys() == set(versions)
    totals, changes, requests = Counter(), Counter(), Counter()
    for tag, result in new.items():
        assert all(d[tag].pop('tag') == tag for d in (old,new))
        access = {'node'} if tag.startswith('node-') else {'sync','asynchronous'}
        assert result.keys() == old[tag].keys() == access
        for name, rows in result.items():
            earlier = old[tag][name]
            assert rows.keys() == earlier.keys() == plan.keys()
            for key, row in rows.items():
                assert json.dumps(row) == json.dumps(expected(key,False)), (tag,key,row)
                assert json.dumps(earlier[key]) == json.dumps(expected(key,True)), (tag,key,earlier[key])
                assert (row[1] == OK) == plan[key]['valid']
                totals[row[1]==OK] += 1
                requests.update(row[0])
                if earlier[key][1] == OK and row[1] != OK:
                    changes[key.split('/')[0]] += 1
    assert totals == {True:850,False:2510}
    assert requests == {'GET':1940,'POST':800}
    assert changes == dict(absent=130,catalog=30,prompt=60,previous=60,conversation=150,
                           **{prefix+k:30 for prefix in ('','input-')
                              for k in ('limit','store','background','metadata')})
    print('checked',sum(totals.values()),'valid',totals[True],'corrected',sum(changes.values()),requests)


if __name__ == '__main__':
    if not __debug__:
        raise SystemExit('Enable Python assertions')
    packages()
    compare()

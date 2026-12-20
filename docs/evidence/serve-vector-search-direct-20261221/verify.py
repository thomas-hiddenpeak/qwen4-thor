"""Check offline SDK calls and the guide. --sdk replays into private in-memory transports."""
import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import csv
import gzip
from hashlib import sha256
import io
import json
from pathlib import Path
import runpy
import subprocess
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
SOURCE = ROOT/'tools/serve_responses'
TAGS = ('python-2.8.1', 'python-2.33.0', 'python-3.42.1', 'python-3.55.1', 'node-6.34.0', 'node-7.47.0')
FIXTURES = runpy.run_path(str(HERE/'cases.py'))
CASES = FIXTURES['cases']()


def verify_archive():
    proof = json.loads((HERE/'readback.json').read_bytes())
    old = json.loads((HERE.parent/'serve-prompt-tool-dispatch-20261221/readback.json').read_bytes())
    assert proof['previous_archive_sha256']==old['final_archive_sha256']
    files = {path: sha256((ROOT/path).read_bytes()).hexdigest() for path in old['files']}
    assert files==proof['files']
    assert set(proof['changed'])=={path for path,h in files.items() if old['files'][path]!=h}=={
        'tools/serve_responses/stream_client.'+ext for ext in ('py','mjs','d.mts')}


def collect(sdk):
    def run(tag):
        cmd = ([sdk[tag], '-IB', HERE/'probe.py', SOURCE] if tag.startswith('python-')
               else ['node', HERE/'probe.mjs', SOURCE, sdk[tag]])
        return json.loads(subprocess.check_output(cmd, input=json.dumps(CASES).encode(), timeout=60))
    with ThreadPoolExecutor(max_workers=3) as pool:
        return dict(zip(TAGS, pool.map(run, TAGS), strict=True))


def verify(data):
    assert set(data) == set(TAGS)
    totals = Counter()
    for tag, record in data.items():
        language, version = tag.split('-')
        entries = ['sync', 'async_'] if language == 'python' else ['node']
        assert record['version'] == version and set(record) == {'version', *entries}
        for entry in entries:
            actual, seen = record[entry], set()
            for auth in (['key'] if version == '2.8.1' else ['key', 'workload']):
                for row in CASES:
                    name = auth+'/'+row['name']
                    seen.add(name)
                    path = '/gateway/v1/vector_stores/'+row['store']+'/search'
                    trace = [] if row['want']=='blocked' else [['POST', path, [], '0', None]]
                    want = dict(trace=trace, outcome=row['want'])
                    assert actual[name] == want, (tag, entry, name, actual[name], want)
                    totals[row['want']] += 1
            assert seen == set(actual)
    assert totals == Counter({'reject':900, 'page':180, 'lost':18, 'blocked':126,
                              **dict.fromkeys(('307','308','404','409','429','503','401'), 18)})
    print(totals.total(), 'observations', dict(totals))


def guide(sdk=None):
    old = HERE.parent/'serve-unconfirmed-direct-20261221/guide.csv'
    current = subprocess.check_output([sys.executable, '-IB', 'tools/serve_audit/single_attempt_guide.py'],
                                      cwd=ROOT, timeout=60)
    assert current == (HERE/'guide.csv').read_bytes()
    rows = list(csv.DictReader(io.StringIO(current.decode())))
    expected = {tag: {r['target']: r['direct_first_send'].split() for r in rows if r['sdk']==tag}
                for tag in TAGS}
    assert all(len(routes)==20 for routes in expected.values())
    assert expected == json.loads((HERE/'imports.json').read_bytes())
    if sdk:
        for tag in TAGS:
            cmd = ([sdk[tag], '-IB', HERE/'load.py'] if tag.startswith('python-')
                   else ['node', HERE/'load.mjs', sdk[tag]])
            result = subprocess.check_output(cmd, cwd=ROOT, input=json.dumps(rows).encode(), timeout=55)
            assert json.loads(result) == {tag: expected[tag]}
        print('Loaded 120 direct SDK entries')
    previous = list(csv.DictReader(io.StringIO(old.read_text())))
    targets = {'/v1/vector_stores/{vector_store_id}/search': ('search_vector_store_once','searchVectorStoreOnce')}
    seen = set()
    for row, before in zip(rows, previous, strict=True):
        if row['target'] not in targets:
            assert row == before
            continue
        seen.add((row['target'], row['sdk']))
        assert row['method'] == 'POST' and row['next_step'] == 'read_activity'
        assert row['get_target']+'/search' == row['target'] and not before['direct_first_send']
        assert row['automatic_retry'] == row['original_result_receipt'] == 'no'
        for key, value in before.items():
            if not key.startswith('direct_'):
                assert row[key] == value
        base = 'tools/serve_responses/vector_search'
        py, js = targets[row['target']]
        sync = base+'.py:'+py
        expected = sync+' '+sync+'_async' if row['sdk'].startswith('python-') else base+'.mjs:'+js
        assert row['direct_first_send'] == expected and row['direct_source'] == HERE.name
        assert row['direct_phase'] == 'send_and_check_once' and row['direct_delivery'] == 'source_checkout'
    assert seen == {(target, tag) for target in targets for tag in TAGS}
    assert len(rows)==120 and sum(bool(r['direct_first_send']) for r in rows)==120
    assert sum(int(r['direct_checks']) for r in rows)==1080
    print('6 new direct send combinations, 120 recovery policies preserved, 1080 selected SDK checks')


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--sdk', type=Path)
    parser.add_argument('--output', type=Path)
    args = parser.parse_args()
    if args.output and not args.sdk:
        parser.error('Provide --sdk to run the in-memory probes')
    target = HERE/'observed.json.gz'
    verify_archive()
    if args.sdk:
        data = collect(json.loads(args.sdk.read_bytes()))
        verify(data)
        if args.output:
            with args.output.open('xb') as out:
                out.write(gzip.compress(json.dumps(data, separators=(',', ':')).encode(), mtime=0))
        else:
            assert data == json.load(gzip.open(target))
    if not args.output:
        verify(json.load(gzip.open(target)))
        guide(json.loads(args.sdk.read_bytes()) if args.sdk else None)

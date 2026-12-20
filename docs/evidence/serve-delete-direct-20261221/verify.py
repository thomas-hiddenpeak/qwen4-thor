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


def identities(folder):
    return {name: sha256((folder/name).read_bytes()).hexdigest()
            for name in ('write_client.py', 'write_client.mjs', 'write_client.d.mts')}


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
                    path = '/gateway/v1/responses/'+(row.get('rid') or row['target'].split('?')[0].split('/')[-1])
                    header = 'responses_multi_agent=v1' if row['multi'] else None
                    options = [path, [['beta', 'true']] if row['beta'] else [], '0', header]
                    trace = [] if row['want']=='blocked' else [['DELETE', *options]]
                    if row.get('read'):
                        trace.append(['GET', *options])
                    want = dict(trace=trace, outcome=row['want'])
                    assert actual[name] == want, (tag, entry, name, actual[name], want)
                    totals[row['want']] += 1
            assert seen == set(actual)
    assert totals == Counter({'reject':1440, 'deleted':144, 'lost':144, 'blocked':144,
                              **dict.fromkeys(('307','308','404','409','429','503','401','visible','unknown'), 72)})
    print(totals.total(), 'observations', dict(totals))


def guide():
    old = HERE.parent/'serve-cancel-direct-20261221/guide.csv'
    current = subprocess.check_output([sys.executable, '-IB', 'tools/serve_audit/single_attempt_guide.py'],
                                      cwd=ROOT, timeout=60)
    assert current == (HERE/'guide.csv').read_bytes()
    rows = list(csv.DictReader(io.StringIO(current.decode())))
    previous = list(csv.DictReader(io.StringIO(old.read_text())))
    regular = '/v1/responses/{response_id}'
    beta = regular+'?beta=true'
    with (HERE.parent/'serve-conversation-pages-20261220/sdk.csv').open() as f:
        indexed = [r for r in csv.DictReader(f) if r['method']=='DELETE' and r['target'] in (regular,beta)]
    assert len(indexed)==12 and {(r['sdk'],r['target']) for r in indexed} == {
        (tag, name) for tag in TAGS for name in (regular,beta)}
    for row in indexed:
        marked = row['target']==beta
        assert (row['single_attempt_only']=='yes') == marked
        assert row['outcomes']==('disconnect' if marked else '409/stored_write_outcome_unknown')
    seen = set()
    for row, before in zip(rows, previous, strict=True):
        if row['target'] != beta:
            assert row == before
            continue
        seen.add((row['target'], row['sdk']))
        assert row['method'] == 'DELETE' and row['next_step'] == 'read_visibility'
        assert row['get_target'] == row['target'] and not before['direct_first_send']
        assert row['automatic_retry'] == row['original_result_receipt'] == 'no'
        for key, value in before.items():
            if not key.startswith('direct_'):
                assert row[key] == value
        base = 'tools/serve_responses/write_client'
        sync = base+'.py:delete_response_once'
        expected = sync+' '+sync+'_async' if row['sdk'].startswith('python-') else base+'.mjs:deleteResponseOnce'
        assert row['direct_first_send'] == expected and row['direct_source'] == HERE.name
        assert row['direct_phase'] == 'send_and_check_once' and row['direct_delivery'] == 'source_checkout'
    assert seen == {(beta, tag) for tag in TAGS}
    assert len(rows)==120 and sum(bool(r['direct_first_send']) for r in rows)==96
    assert sum(int(r['direct_checks']) for r in rows)==864
    print('6 new beta entries, 6 ordinary variants separately checked, 120 recovery policies preserved, 864 selected SDK checks')


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--sdk', type=Path)
    parser.add_argument('--output', type=Path)
    args = parser.parse_args()
    if args.output and not args.sdk:
        parser.error('Provide --sdk to run the in-memory probes')
    target = HERE/'observed.json.gz'
    assert identities(SOURCE) == json.loads((HERE/'helpers.json').read_bytes())['current']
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
        guide()

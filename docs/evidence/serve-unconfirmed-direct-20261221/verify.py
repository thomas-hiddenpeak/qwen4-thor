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
                    chat = row['action'] == 'chatkit'
                    root = '/chatkit/sessions/' if chat else '/uploads/'
                    path = '/gateway/v1'+root+row['params']['id']+('/complete' if row['action']=='complete' else '/cancel')
                    header = 'chatkit_beta=v1' if chat else None
                    trace = [] if row['want']=='blocked' else [['POST', path, [], '0', header]]
                    want = dict(trace=trace, outcome=row['want'])
                    assert actual[name] == want, (tag, entry, name, actual[name], want)
                    totals[row['want']] += 1
            assert seen == set(actual)
    assert totals == Counter({'reject':1026, 'completed':144, 'cancelled':72, 'expired':36, 'lost':108,
                              'blocked':162, **dict.fromkeys(('307','308','404','409','429','503','401'), 54)})
    print(totals.total(), 'observations', dict(totals))


def guide():
    old = HERE.parent/'serve-delete-direct-20261221/guide.csv'
    current = subprocess.check_output([sys.executable, '-IB', 'tools/serve_audit/single_attempt_guide.py'],
                                      cwd=ROOT, timeout=60)
    assert current == (HERE/'guide.csv').read_bytes()
    rows = list(csv.DictReader(io.StringIO(current.decode())))
    previous = list(csv.DictReader(io.StringIO(old.read_text())))
    targets = {'/v1/uploads/{upload_id}/complete':('complete_upload_once','completeUploadOnce'),
               '/v1/uploads/{upload_id}/cancel':('cancel_upload_once','cancelUploadOnce'),
               '/v1/chatkit/sessions/{session_id}/cancel':('cancel_chatkit_session_once','cancelChatKitSessionOnce')}
    seen = set()
    for row, before in zip(rows, previous, strict=True):
        if row['target'] not in targets:
            assert row == before
            continue
        seen.add((row['target'], row['sdk']))
        assert row['method'] == 'POST' and row['next_step'] == 'unconfirmed'
        assert not row['get_target'] and not before['direct_first_send']
        assert row['automatic_retry'] == row['original_result_receipt'] == 'no'
        for key, value in before.items():
            if not key.startswith('direct_'):
                assert row[key] == value
        base = 'tools/serve_responses/write_client'
        py, js = targets[row['target']]
        sync = base+'.py:'+py
        expected = sync+' '+sync+'_async' if row['sdk'].startswith('python-') else base+'.mjs:'+js
        assert row['direct_first_send'] == expected and row['direct_source'] == HERE.name
        assert row['direct_phase'] == 'send_and_check_once' and row['direct_delivery'] == 'source_checkout'
    assert seen == {(target, tag) for target in targets for tag in TAGS}
    assert len(rows)==120 and sum(bool(r['direct_first_send']) for r in rows)==114
    assert sum(int(r['direct_checks']) for r in rows)==1026
    print('18 new direct send combinations, 120 recovery policies preserved, 1026 selected SDK checks')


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

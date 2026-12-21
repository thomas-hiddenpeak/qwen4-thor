"""Verify delivery hashes, native records and SDK traces without external services."""
import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import gzip
from hashlib import sha256
import json
from pathlib import Path
import runpy
import subprocess
import sys

HERE = Path(__file__).resolve().parent
PRIOR = HERE.parent/'serve-response-stream-errors-20261221'
BUILDER = HERE.parent/'serve-tool-result-builder-20261221'
VECTORS = runpy.run_path(str(HERE/'cases.py'))
VERSIONS = ('python-2.8.1','python-2.33.0','python-3.42.1','python-3.55.1','node-6.34.0','node-7.47.0')


def packages():
    new, old = [json.loads((f/'readback.json').read_bytes()) for f in (HERE, PRIOR)]
    assert new['previous_archive_sha256'] == old['final_archive_sha256'] != new['final_archive_sha256']
    assert len(new['files']) == 8 and set(new['files']) == set(old['files'])
    changed = {k for k,v in new['files'].items() if old['files'][k] != v}
    assert changed == set(new['changed']) == {'tools/serve_responses/stream_client.'+s for s in ('py','mjs','d.mts')}
    return dict(old=old,new=new)


def collect(sdk, work):
    roots = packages()
    for phase, pin in roots.items():
        assert sha256((work/(phase+'.tar.gz')).read_bytes()).hexdigest() == pin['final_archive_sha256']
        for path, digest in pin['files'].items():
            assert sha256((work/phase/path).read_bytes()).hexdigest() == digest
    cases = VECTORS['cases']()
    regression = runpy.run_path(str(BUILDER/'cases.py'))['cases']()
    def probe(phase, tag):
        legacy = phase == 'previous'
        package = 'new' if legacy else phase
        folder = BUILDER if legacy else HERE
        cmd = ([sdk[tag], '-IB', folder/'client.py', work/package, package] if tag.startswith('python-')
               else ['node', folder/'client.mjs', work/package, sdk[tag]])
        raw = json.dumps(regression if legacy else cases).encode()
        return json.loads(subprocess.check_output(cmd, input=raw, timeout=75))
    with ThreadPoolExecutor(max_workers=3) as pool:
        jobs = {(p,t):pool.submit(probe,p,t) for p in ('old','new','previous') for t in VERSIONS}
        return {p:{t:jobs[p,t].result() for t in VERSIONS} for p in ('old','new','previous')}


def verify(record):
    packages()
    VECTORS['validate'](json.loads((HERE/'native.json').read_bytes()))
    expected = json.load(gzip.open(BUILDER/'observed.json.gz'))['new']
    assert record['previous'] == expected
    print('700 original builder observations unchanged')
    cases = VECTORS['cases']()
    for phase in ('old','new'):
        totals = Counter()
        assert set(record[phase]) == set(VERSIONS)
        for tag, logs in record[phase].items():
            assert logs['version'] == tag.split('-')[1]
            clients = ('sync','asynchronous') if tag.startswith('python-') else ('node',)
            assert set(logs) == {'version',*clients}
            for client in clients:
                assert len(logs[client]) == 200
                for key, row in cases.items():
                    ok = row['old' if phase=='old' else 'ok']
                    append = row['route'] == 'append'
                    for beta in ((False,) if append else (False,True)):
                        name = ('beta/' if beta else 'standard/')+key
                        path = ('/v1/conversations/conv_test/items' if append else
                                '/v1/responses'+('?beta=true' if beta else ''))
                        want = [ok, ok, [['POST',path,row['body']]] if ok else []]
                        actual = logs[client][name]
                        assert actual == want, (phase, tag, client, name, actual, want)
                        totals['accepted' if ok else 'rejected'] += 1
        assert totals == (dict(accepted=300,rejected=1700) if phase=='old' else dict(accepted=620,rejected=1380))
        print(phase, dict(totals))


if __name__ == '__main__':
    p = argparse.ArgumentParser()
    p.add_argument('--sdk', type=Path)
    p.add_argument('--work', type=Path)
    p.add_argument('--save', type=Path)
    p.add_argument('--contract', action='store_true')
    args = p.parse_args()
    if args.contract:
        sys.path.insert(0, str(HERE.parents[2]))
        from tools.serve_protocol.check_contract import load_validators
        validators = load_validators()
        valid = [v for v in VECTORS['cases']().values() if v['ok']]
        assert len(valid) == 34
        for row in valid:
            key = 'conversation_items_create' if row['route'] == 'append' else 'responses'
            validators[key].validate(row['body'])
        print(len(valid), 'accepted contracts')
    if args.sdk:
        assert args.work
        data = collect(json.loads(args.sdk.read_bytes()), args.work)
        if args.save:
            with args.save.open('xb') as stream:
                stream.write(gzip.compress(json.dumps(data,separators=(',',':')).encode(),mtime=0))
        else:
            assert data == json.load(gzip.open(HERE/'observed.json.gz'))
    else:
        data = json.load(gzip.open(HERE/'observed.json.gz'))
    verify(data)

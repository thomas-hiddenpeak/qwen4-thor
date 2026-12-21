"""Read the recorded Thor compact and count replies through each pinned client."""
from concurrent.futures import ThreadPoolExecutor
import gzip
import json
from pathlib import Path
import runpy
import subprocess
import sys


HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
BASE = HERE.parent / 'serve-compute-selectors-20261221'
TAGS = runpy.run_path(str(BASE/'replay.py'))['TAGS']


def cases():
    for row in json.loads(gzip.decompress((HERE/'http.json.gz').read_bytes()))['requests']:
        target = row['path'].split('?')[0].split('/')[-1]
        if target not in ('compact', 'input_tokens'):
            continue
        body = row['body']
        want = ('window' if target == 'compact' else body.get('input_tokens'))
        if row['status'] != 200:
            want = str(row['status'])
        yield dict(path=target, name=row['name'], request=row['request'],
                   beta=row['path'].endswith('?beta=true'), agent=row['multi_agent'],
                   code=row['status'], raw=json.dumps(body), headers={}, want=want)


def check(data):
    total = 0
    assert set(data) == set(TAGS)
    for tag in TAGS:
        modes = ('node',) if tag.startswith('node-') else ('sync', 'async_')
        auth = ('key',) if tag == 'python-2.8.1' else ('key', 'workload')
        assert set(data[tag]) == {'version', *modes}
        assert data[tag]['version'] == tag.split('-')[1]
        for mode in modes:
            expected = {}
            for r in cases():
                beta = 'responses_multi_agent=v1' if r['agent'] else None
                query = [['beta','true']] if r['beta'] else []
                path = '/gateway/v1/responses/' + r['path']
                for method in auth:
                    key = method + '/' + r['name']
                    expected[key] = dict(trace=[['POST',path,query,'0',beta]], outcome=r['want'])
            assert data[tag][mode] == expected, (tag, mode)
            total += len(expected)
    return total


def collect(paths):
    inputs = json.dumps(list(cases())).encode()
    source = ROOT/'tools/serve_responses'

    def run(tag):
        cmd = ([paths[tag], '-IB', BASE/'probe.py', source, 'current'] if tag.startswith('python-')
               else ['node', BASE/'probe.mjs', source, paths[tag], 'current'])
        return json.loads(subprocess.check_output(cmd, input=inputs, timeout=90))

    with ThreadPoolExecutor(3) as pool:
        data = dict(zip(TAGS, pool.map(run, TAGS), strict=True))
    print('SDK calls',check(data))
    return data


if __name__ == '__main__':
    records = collect(json.loads(Path(sys.argv[1]).read_bytes()))
    Path(sys.argv[2]).write_bytes(gzip.compress(json.dumps(records, sort_keys=True).encode(), mtime=0))

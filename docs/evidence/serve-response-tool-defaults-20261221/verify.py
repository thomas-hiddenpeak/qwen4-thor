"""Verify the two pinned standalone readers with real SDKs and isolated transports."""
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import gzip
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
RUN = HERE.parent/'serve-structured-dispatch-20261220'
PRIOR = HERE.parent/'serve-structured-refusal-20261221'
TAGS = ('python-2.8.1','python-2.33.0','python-3.42.1','python-3.55.1','node-6.34.0','node-7.47.0')
sys.path.insert(0,str(HERE))
from cases import fixtures


def read(path):
    return json.loads(path.read_bytes())


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def versions():
    return dict(old=read(PRIOR/'readback.json'),new=read(HERE/'readback.json'))


def collect(work, sdk, rows):
    result = {}

    def run(tag):
        data = dict(rows)
        for name,row in rows.items():
            if side == 'new' and row['invalid'] and row['mode'].startswith('key-'):
                data[name] = dict(row,rid=None)
                if tag.startswith('node-'):
                    del data[name]['rid']
        cmd = ([sdk[tag],'-IB',RUN/'read.py',home] if tag.startswith('python-') else
               ['node',RUN/'read.mjs',home,sdk[tag]])
        values = json.loads(subprocess.check_output(cmd,input=json.dumps(data).encode(),timeout=120))
        assert values.pop('tag')==tag
        return tag,values

    for side,info in versions().items():
        home = work/side
        assert digest(work/(side+'.tar.gz'))==info['final_archive_sha256']
        assert all(digest(home/f)==h for f,h in info['files'].items())
        with ThreadPoolExecutor(3) as pool:
            result[side]=dict(sha256=info['final_archive_sha256'],clients=dict(pool.map(run,TAGS)))
    return result


def check(rows, observations):
    assert set(observations) == {'old','new'}
    for side,info in versions().items():
        result = observations[side]
        assert result['sha256'] == info['final_archive_sha256']
        assert set(result['clients']) == set(TAGS)
        counts = Counter()
        for tag,clients in result['clients'].items():
            assert set(clients) == ({'sync','asynchronous'} if tag.startswith('python') else {'node'})
            for api,record in clients.items():
                assert record.keys() == rows.keys()
                for name,row in rows.items():
                    rejected = side == 'new' and row['invalid']
                    state = 'rejected' if rejected else ('plain' if row['calls'] else 'answer')
                    mode = 'stream' if row['route']=='live' else row['mode']
                    reads = [True,False] if mode == 'lookup' else [mode not in ('get','key-json')]
                    done = mode == 'stream' and not rejected
                    position = None
                    if mode == 'stream':
                        position = row['last'] if done else {0:None,1:0,-1:1}[row['index']]
                    elif mode == 'lookup':
                        position = 1
                    expected = [reads, state, done, position]
                    assert record[name] == expected, (side, tag, api, name, record[name], expected)
                    counts[state] += 1
        assert counts == (dict(plain=5720,answer=2860) if side == 'old'
                          else dict(plain=1640,answer=820,rejected=6120))
    print('8580 paired SDK reads, 2460 preserved, 6120 new rejections')


if __name__ == '__main__':
    assert __debug__
    rows = fixtures()
    pins = versions()
    assert pins['new']['previous_archive_sha256'] == pins['old']['final_archive_sha256']
    assert pins['old']['files'].keys() == pins['new']['files'].keys()
    assert [f for f,h in pins['new']['files'].items() if pins['old']['files'][f]!=h] == [
        'tools/serve_responses/stream_client.mjs', 'tools/serve_responses/stream_client.py']
    if len(sys.argv) == 3:
        work = Path(sys.argv[1])
        values = collect(work,read(Path(sys.argv[2])),rows)
        check(rows,values)
        (work/'observations.json.gz').write_bytes(gzip.compress(
            json.dumps(values,separators=(',',':'),sort_keys=True).encode(),mtime=0))
    else:
        assert len(sys.argv) == 1
        check(rows,json.loads(gzip.decompress((HERE/'observations.json.gz').read_bytes())))

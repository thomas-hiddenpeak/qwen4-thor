"""Compare raw generated multipart names before and after the first review."""
import json
from pathlib import Path
import runpy
import subprocess

HERE = Path(__file__).resolve().parent


def samples():
    rows = runpy.run_path(str(HERE/'verify.py'))['cases']()
    for row in rows:
        if row['kind'] != 'file' or not row['name'].endswith('/ordinary'):
            continue
        for filename in ('dir/answer.txt', '目录/测试.txt', '/client/files/data.txt'):
            name = filename.rsplit('/',1)[1]
            yield dict(row, name=row['name']+'/'+filename, source=dict(row['source'],filename=filename),
                       wire=json.dumps(dict(json.loads(row['wire']),filename=name)))


def collect(sdk, source):
    rows = list(samples())
    return {tag:json.loads(subprocess.check_output(
        ['node',HERE/'probe.mjs',source,'checked',sdk[tag]],input=json.dumps(dict(rows=rows)).encode(),timeout=20))
        for tag in ('node-6.34.0','node-7.47.0')}


def check():
    data = json.loads((HERE/'names.json').read_bytes())
    expected = runpy.run_path(str(HERE/'verify.py'))['expected']
    for side in ('initial','fixed'):
        clients = data[side]
        assert set(clients) == {'node-6.34.0','node-7.47.0'}
        for tag, result in clients.items():
            assert result['version'] == tag.split('-')[1]
            assert len(result['node']) == 6
            for row in samples():
                _,sent = expected(row, True)
                sent[0][4][0][1][2] = row['source']['filename'].rsplit('/',1)[1]
                assert result['node'][row['name']] == (['rejected',sent] if side=='initial' else ['stopped',[]])
    print('12 Node pairs stopped before the SDK could send a different filename')

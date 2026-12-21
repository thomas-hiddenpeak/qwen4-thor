"""Submit the same 40 result pairs when creating new native conversations."""
from hashlib import sha256
import json
from pathlib import Path
import runpy
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
VECTORS = HERE.parent/'serve-function-media-continuation-20261221'


def inputs():
    native = json.loads((VECTORS/'native.json').read_bytes())
    for key, row in runpy.run_path(str(VECTORS/'cases.py'))['cases']().items():
        if row['route'] != 'append':
            continue
        call = dict(row['resource']['output'][0])
        del call['id']
        body = dict(items=[call] + row['body']['items'])
        yield key, body, native[key]['status']


def check(replies):
    assert len(replies) == 40
    for key, body, status in inputs():
        assert replies[key]['body'] == body
        assert replies[key]['reply']['status'] == status, (key, replies[key]['reply'])


if __name__ == '__main__':
    binary = Path(sys.argv[1]).resolve()
    link = json.loads((HERE.parent/'serve-history-media-pages-20261221/native-link.json').read_bytes())
    assert sha256(binary.read_bytes()).hexdigest() == link['binary']
    data = {}
    with tempfile.TemporaryDirectory(dir=sys.argv[2]) as root, subprocess.Popen(
            [binary, Path(root)/'store'], text=True, stdin=-1, stdout=-1) as child:
        for key, body, _ in inputs():
            task = dict(op='POST', path='/v1/conversations', body=body)
            print(json.dumps(task), file=child.stdin, flush=True)
            data[key] = dict(body=body, reply=json.loads(child.stdout.readline()))
        child.stdin.close()
        assert child.wait(timeout=10) == 0
    with Path(sys.argv[3]).open('x') as sink:
        json.dump(data, sink, indent=2)
        sink.write('\n')
    check(data)
    print(len(data), 'creation outcomes')

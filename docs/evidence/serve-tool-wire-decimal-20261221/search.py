"""Recheck the existing search constraints against the original acceptance."""
import gzip
import json
from pathlib import Path
import runpy
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent / 'serve-search-declarations-20261220'
search = runpy.run_path(str(ROOT/'verify.py'))


def controls(settings=None, work=None):
    path = HERE/'search.json.gz'
    groups = search['fixtures']()
    if work:
        receipt = json.loads((HERE/'readback.json').read_bytes())
        pin = dict(new=receipt)
        generated = search['collect'](work, settings, groups, pin)
        values = json.loads(gzip.decompress(generated.read_bytes()))['new']
        path.write_bytes(gzip.compress(json.dumps(values,sort_keys=True,separators=(',',':')).encode(),mtime=0))
    recorded = json.loads(gzip.decompress((ROOT/'observations.json.gz').read_bytes()))
    actual = json.loads(gzip.decompress(path.read_bytes()))
    assert actual == recorded['new']
    print('search controls',search['check'](dict(old=recorded['old'],new=actual),groups))


if __name__ == '__main__':
    if len(sys.argv) == 3:
        controls(json.loads(Path(sys.argv[1]).read_bytes()),Path(sys.argv[2]))
    else:
        controls()

"""Check the changed reader against the adjacent program cancellation and answer paths."""
from concurrent.futures import ThreadPoolExecutor
import gzip
from hashlib import sha256
import json
from pathlib import Path
import runpy
import subprocess
import sys

HERE = Path(__file__).resolve().parent
CANCEL = HERE.parent/'serve-cancel-tools-20261222'
ANSWERS = HERE.parent/'serve-sdk-parsed-20261222'


def subset(values):
    return {key:row for key,row in values.items() if key.startswith('program/')}


def baseline():
    tools = json.loads(gzip.decompress((CANCEL/'new.json.gz').read_bytes()))
    for tag,variants in tools.items():
        for mode,rows in variants.items():
            if mode!='tag':
                variants[mode] = subset(rows)
    return dict(cancel=tools,answers=json.loads(gzip.decompress((ANSWERS/'observations.json.gz').read_bytes())))


def run(sdk, root, out):
    pins = json.loads((HERE/'readback.json').read_bytes())
    for path,digest in pins['files'].items():
        assert sha256((root/path).read_bytes()).hexdigest()==digest
    expected = baseline()
    actual = {}
    for name,source in (('cancel',CANCEL),('answers',ANSWERS)):
        cases = runpy.run_path(str(source/'cases.py'))
        plan = subset(dict(cases['cases']())) if name=='cancel' else cases['fixtures'](HERE.parent)
        payload = json.dumps(plan).encode()
        print(name,len(plan) if name=='cancel' else len(plan['plan']),sha256(payload).hexdigest(),flush=True)

        def read(tag):
            cmd = [sdk[tag],'-IB',source/'read.py',root] if tag.startswith('python-') else [
                'node',source/'read.mjs',root,sdk[tag]]
            return tag,json.loads(subprocess.check_output(cmd, input=payload, timeout=100))

        with ThreadPoolExecutor(3) as pool:
            actual[name] = dict(pool.map(read,expected[name]))
    out.write_bytes(gzip.compress(json.dumps(actual,sort_keys=True).encode(),mtime=0))
    assert actual==expected


if __name__=='__main__':
    if not __debug__:
        raise SystemExit('Enable Python assertions')
    sdk,root,out = sys.argv[1:]
    run(json.loads(Path(sdk).read_bytes()),Path(root),Path(out))

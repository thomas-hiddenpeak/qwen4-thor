"""Check the affected selector and Evals authentication contracts on the new archives."""
from concurrent.futures import ThreadPoolExecutor
import gzip
import json
import os
from pathlib import Path
import runpy
import subprocess
import sys


root, sdk, package = map(Path, sys.argv[1:])
paths = json.loads(sdk.read_bytes())
source = package/'tools/serve_responses'
evidence = root/'docs/evidence'
selectors = evidence/'serve-response-selector-headers-20261221'
evaluations = evidence/'serve-eval-wire-20261220'
prior = runpy.run_path(str(selectors/'verify.py'))
assert prior['collect'](paths,source)==json.loads(gzip.decompress((selectors/'after.json.gz').read_bytes()))
prior['check_edges'](paths,source)
print('1224 selector cases preserved')

cases = runpy.run_path(str(evaluations/'cases.py'))
_, auth = cases['fixtures'](evidence)
baseline = json.loads(gzip.decompress((evaluations/'observed.json.gz').read_bytes()))
env = {k:v for k,v in os.environ.items() if not k.startswith(('OPENAI_','AZURE_OPENAI_'))}


def identity(tag):
    if tag.startswith('python-'):
        cmd = [paths[tag],'-IB',evaluations/'identity.py',package]
    else:
        cmd = ['node',evaluations/'identity.mjs',package,paths[tag],tag.split('-')[1]]
    item = json.loads(subprocess.check_output(cmd,input=json.dumps(auth).encode(),timeout=60,env=env))
    assert item==baseline[tag]['identity']['new'], tag
    return sum(len(item[mode]) for mode in ('sync','async_') if mode in item)


with ThreadPoolExecutor(max_workers=3) as pool:
    count = sum(pool.map(identity,prior['TAGS']))
assert count==72, count
print(count, 'Evals authentication cases preserved')

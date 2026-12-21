"""Capture affected responses through isolated SDK transports in the old and current archives."""
from concurrent.futures import ThreadPoolExecutor
import gzip
from hashlib import sha256
import json
from pathlib import Path
import runpy
import subprocess
import sys

HERE = Path(__file__).resolve().parent
PREVIOUS = HERE.parent/'serve-search-history-decimals-20261222'
TAGS = runpy.run_path(str(PREVIOUS/'collect.py'))['TAGS']


def collect(sdk, root, mode, output):
    old = mode == 'old'
    side = 'old' if old else 'new'
    pins = json.loads(((PREVIOUS if old else HERE)/'readback.json').read_bytes())
    pages = json.loads((HERE/'pages.json').read_bytes())[side]
    archive = root/(side + '-q4t-chat-responses-handoff.tar.gz')
    assert sha256(archive.read_bytes()).hexdigest() == pins['final_archive_sha256']
    for folder, files in ((side, pins['files']), ('page-'+side, pages)):
        for name, expected in files.items():
            assert sha256((root/folder/name).read_bytes()).hexdigest() == expected
    rows = dict(runpy.run_path(str(HERE/'cases.py'))['rows']())
    # The 384 old base cases already have a receipt. Only sample additional rows.
    if old:
        rows = {k: r for k, r in rows.items() if k.split('/')[1] in ('above', 'precise-in', 'precise-nin')}
    payload = json.dumps(rows).encode()

    def run(tag):
        if tag.startswith('python-'):
            cmd = [sdk[tag], '-IB', PREVIOUS/'read.py', root/side, root/('page-'+side)]
        else:
            script = HERE/'read.mjs' if mode == 'exact' else PREVIOUS/'read.mjs'
            cmd = ['node', script, root/side, sdk[tag], root/('page-'+side)]
        obs = json.loads(subprocess.check_output(cmd, input=payload, timeout=90))
        assert obs['tag'] == tag
        return tag, obs

    with ThreadPoolExecutor(3) as pool:
        runs = dict(pool.map(run, [tag for tag in TAGS if mode != 'default' or tag.startswith('node-')]))
    output.write_bytes(gzip.compress(json.dumps(runs, sort_keys=True).encode(), mtime=0))


if __name__ == '__main__':
    if not __debug__:
        raise SystemExit('Enable Python assertions')
    plan, root, mode, output = sys.argv[1:]
    assert mode in ('old', 'exact', 'default')
    collect(json.loads(Path(plan).read_bytes()), Path(root), mode, Path(output))

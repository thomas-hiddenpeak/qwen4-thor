"""Read the exact verified before/after packages, with no network traffic."""
from concurrent.futures import ThreadPoolExecutor
import gzip
from hashlib import sha256
import json
from pathlib import Path
import runpy
import subprocess
import sys

HERE = Path(__file__).resolve().parent
TAGS = ('python-2.8.1', 'python-2.33.0', 'python-3.42.1', 'python-3.55.1', 'node-6.34.0', 'node-7.47.0')


def collect(sdk, root, side, out):
    review = side in ('initial', 'revised')
    payload = json.dumps(dict(runpy.run_path(str(HERE/'cases.py'))['cases'](review))).encode()
    pins = dict(initial=HERE/'initial-readback.json', old=HERE.parent/'serve-sdk-query-20261222/readback.json')
    pins = pins.get(side, HERE/'readback.json')
    if review:
        side = 'new'
    manifest = json.loads(pins.read_bytes())
    archive = root/(side + '-q4t-chat-responses-handoff.tar.gz')
    assert sha256(archive.read_bytes()).hexdigest() == manifest['final_archive_sha256']
    for name, expected in manifest['files'].items():
        assert sha256((root/side/name).read_bytes()).hexdigest() == expected

    def run(tag):
        cmd = [sdk[tag], '-IB', HERE/'client.py', root/side] if tag.startswith('python-') else [
            'node', HERE/'client.mjs', root/side, sdk[tag]]
        obs = json.loads(subprocess.check_output(cmd, input=payload, timeout=90))
        assert obs['version'] == tag.split('-')[1]
        return tag, obs

    with ThreadPoolExecutor(3) as pool:
        runs = dict(pool.map(run, TAGS))
    out.write_bytes(gzip.compress(json.dumps(runs, sort_keys=True).encode(), mtime=0))


if __name__ == '__main__':
    if not __debug__:
        raise SystemExit('Enable Python assertions')
    plan, root, side, out = sys.argv[1:]
    assert side in ('old', 'new', 'initial', 'revised')
    collect(json.loads(Path(plan).read_bytes()), Path(root), side, Path(out))

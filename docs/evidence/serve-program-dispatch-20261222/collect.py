"""Use the SDK in-process transport for the verified package, checking program ownership during recovery."""
from concurrent.futures import ThreadPoolExecutor
import gzip
from hashlib import sha256
import json
from pathlib import Path
import runpy
import subprocess
import sys

HERE = Path(__file__).resolve().parent
TAGS = ('python-2.8.1','python-2.33.0','python-3.42.1','python-3.55.1','node-6.34.0','node-7.47.0')


def collect(sdk, root, side, out):
    driver = HERE.parent/'serve-parent-history-20261222' if side=='adjacent' else HERE
    plan = dict(runpy.run_path(str(driver/'cases.py'))['cases']())
    # The previous public API accepted the same complete history, without the new local option.
    if side=='old':
        for row in plan.values():
            row['history'].pop('program_dispatches',None)
    payload = json.dumps(plan).encode()
    print(len(plan),sha256(payload).hexdigest(),flush=True)
    if side=='adjacent':
        side='new'
    pins = (HERE if side == 'new' else HERE.parent/'serve-parent-history-20261222')/'readback.json'
    manifest = json.loads(pins.read_bytes())
    archive = root/(side + '-q4t-chat-responses-handoff.tar.gz')
    assert sha256(archive.read_bytes()).hexdigest() == manifest['final_archive_sha256']
    for name, expected in manifest['files'].items():
        assert sha256((root/side/name).read_bytes()).hexdigest() == expected

    def run(tag):
        cmd = [sdk[tag], '-IB', driver/'read.py', root/side] if tag.startswith('python-') else [
            'node', driver/'read.mjs', root/side, sdk[tag]]
        obs = json.loads(subprocess.check_output(cmd, input=payload, timeout=100))
        assert obs['tag'] == tag
        return tag, obs

    with ThreadPoolExecutor(3) as pool:
        runs = dict(pool.map(run,TAGS))
    out.write_bytes(gzip.compress(json.dumps(runs,sort_keys=True).encode(),mtime=0))


if __name__ == '__main__':
    if not __debug__:
        raise SystemExit('Enable Python assertions')
    sdk,root,side,out = sys.argv[1:]
    assert side in ('old','new','adjacent')
    collect(json.loads(Path(sdk).read_bytes()),Path(root),side,Path(out))

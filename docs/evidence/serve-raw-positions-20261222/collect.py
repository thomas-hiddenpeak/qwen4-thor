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
    cases = runpy.run_path(str(HERE/'cases.py'))
    rows = dict(cases['cases']())
    supplement = side == 'extra'
    if supplement:
        side = 'old'
        rows = {key:r for key,r in rows.items() if "/exponent/" in key and key.split("/")[1] in ("tool","content","slot")}
        assert len(rows) == 12
    elif side == 'old':
        # Reproduce the first generator, which spelled zero as 00e-1.
        rows = {k:v for k,v in rows.items() if '/bad-json/' not in k}
        for k,r in rows.items():
            if '/exponent/' in k and k.split('/')[1] in ('tool','content','slot'):
                r['wire'] = r['wire'].replace(':0e-1',':00e-1')
        assert len(rows) == 164
    payload = json.dumps(rows).encode()
    pins = (HERE if side == 'new' else HERE.parent/'serve-search-raw-answer-20261222')/'readback.json'
    manifest = json.loads(pins.read_bytes())
    archive = root/(side + '-q4t-chat-responses-handoff.tar.gz')
    assert sha256(archive.read_bytes()).hexdigest() == manifest['final_archive_sha256']
    for name, expected in manifest['files'].items():
        assert sha256((root/side/name).read_bytes()).hexdigest() == expected

    for name, expected in json.loads((HERE/'pages.json').read_bytes())[side].items():
        assert sha256((root/('page-'+side)/name).read_bytes()).hexdigest() == expected

    def run(tag):
        cmd = [sdk[tag], '-IB', HERE.parent/'serve-search-history-decimals-20261222'/'read.py', root/side, root/('page-'+side)] if tag.startswith('python-') else [
            'node', HERE.parent/'serve-search-history-decimals-20261222'/'read.mjs', root/side, sdk[tag], root/('page-'+side)]
        obs = json.loads(subprocess.check_output(cmd, input=payload, timeout=90))
        assert obs['tag'] == tag
        return tag, obs

    with ThreadPoolExecutor(3) as pool:
        selected = [v for v in TAGS if v.startswith('python-')] if side == 'new' else TAGS
        runs = dict(pool.map(run, selected))
    out.write_bytes(gzip.compress(json.dumps(runs, sort_keys=True).encode(), mtime=0))


if __name__ == '__main__':
    if not __debug__:
        raise SystemExit('Enable Python assertions')
    plan, root, side, out = sys.argv[1:]
    assert side in ('old', 'extra', 'new')
    collect(json.loads(Path(plan).read_bytes()), Path(root), side, Path(out))

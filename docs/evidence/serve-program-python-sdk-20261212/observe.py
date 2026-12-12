"""Replay missing SDK versions from immutable Thor wire evidence, without a service."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import gzip
import hashlib
import json
from pathlib import Path
import subprocess
import tempfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
SOURCE = HERE.parent/'serve-program-python-20261212'
EXPECTED = {'python-2.8.1','python-2.33.0','python-3.42.1','python-3.55.1','node-6.34.0','node-7.47.0'}


def read_sdk(command):
    return json.loads(subprocess.check_output([str(a) for a in command], cwd=ROOT, timeout=120))


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('--sdk-plan', type=Path, required=True)
    cli.add_argument('--output', type=Path, required=True)
    args = cli.parse_args()
    plan = json.loads(args.sdk_plan.read_bytes())
    dest = args.output.resolve()
    if not any(dest.is_relative_to(ROOT/n) for n in ('build','.q4t-work')):
        cli.error('place the result under build or .q4t-work')
    if set(plan['sdks']) != EXPECTED:
        cli.error('expected the six exact SDK versions')
    dest.parent.mkdir(parents=True, exist_ok=True)
    wire = json.loads(gzip.decompress((SOURCE/'execution-wire.json.gz').read_bytes()))
    resource = json.loads(wire['stored'])
    existing = json.loads((SOURCE/'sdk.json').read_bytes())
    prior = {kind+'-'+row['version']:row for kind,row in existing.items()}
    assert set(prior) == {'python-3.55.1','node-7.47.0'}
    digest = lambda name: hashlib.sha256(wire[name].encode()).hexdigest()
    with tempfile.TemporaryDirectory(dir=dest.parent) as temporary:
        capture = Path(temporary)
        for name in ('stored','replay'):
            (capture/(name+'.wire.gz')).write_bytes(gzip.compress(wire[name].encode(),mtime=0))
        def sample(key):
            sdk = plan['sdks'][key]
            if key in prior:
                row = prior[key]
            elif key.startswith('python-'):
                row = read_sdk([sdk,'-IB',SOURCE/'read_sdk.py',capture])
            else:
                row = read_sdk([plan['node'],SOURCE/'read_sdk.mjs',sdk,capture])
            assert row['id'] == resource['id'] and key.endswith('-'+row['version'])
            item = dict(default_reader=row, reused_default=key in prior)
            if key.startswith('python-'):
                item['strict'] = read_sdk([sdk,'-IB',HERE/'strict.py'])
            return key,item
        with ThreadPoolExecutor(max_workers=4) as pool:
            matrix = dict(pool.map(sample, sorted(EXPECTED)))
    result = dict(stored_sha256=digest('stored'),replay_sha256=digest('replay'),
                  transport='Original device bytes, Python MockTransport and Node injected fetch',
                  entries=matrix, model_starts=0)
    with dest.open('x') as file:
        json.dump(result,file,indent=2)
        file.write('\n')


if __name__ == '__main__':
    main()

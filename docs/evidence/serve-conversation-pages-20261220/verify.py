"""Verify the wire observations. Use --sdk to rerun without a network."""
import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import gzip
from hashlib import sha256
import json
from pathlib import Path
import runpy
import subprocess
import sys

HERE = Path(__file__).resolve().parent
SOURCE = HERE.parents[2]/'tools/serve_responses'
TAGS = ('python-2.8.1', 'python-2.33.0', 'python-3.42.1', 'python-3.55.1', 'node-6.34.0', 'node-7.47.0')
CASES = runpy.run_path(str(HERE/'cases.py'))['cases']()


def identities(folder):
    return {name: sha256((folder/name).read_bytes()).hexdigest()
            for name in ('write_client.py', 'write_client.mjs', 'write_client.d.mts')}


def collect(sdk):
    payload = json.dumps(CASES).encode()

    def run(tag):
        cmd = ([sdk[tag], '-IB', HERE/'probe.py', SOURCE] if tag.startswith('python-')
               else ['node', HERE/'probe.mjs', SOURCE, sdk[tag]])
        return json.loads(subprocess.check_output(cmd, input=payload, timeout=60))

    with ThreadPoolExecutor(max_workers=3) as pool:
        return dict(zip(TAGS, pool.map(run, TAGS), strict=True))


def verify(data):
    sys.path.insert(0, str(HERE.parents[2]))
    from tools.serve_audit import sdk_recovery_matrix as matrix
    from tools.serve_audit import stored_write_matrix as recovery
    rows = list(recovery.conversation_page_rows(HERE.parent, data))
    assert len(rows) == 306
    events = recovery.with_conversation_pages(HERE.parent, clients=data)
    assert events.encode() == (HERE/'matrix.csv').read_bytes()
    catalogue = matrix.join(observations=events, **matrix.inputs(HERE.parent))
    assert catalogue.encode() == (HERE/'sdk.csv').read_bytes()
    totals = matrix.summary(catalogue)
    assert (totals['observations'], totals['sdk_rows'], totals['with_observations'],
            totals['single_attempt_only']) == (4514, 1434, 840, 120)
    print(len(rows), 'conversation page SDK observations', dict(Counter(row[-2] for row in rows)))


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--sdk', type=Path)
    parser.add_argument('--output', type=Path)
    args = parser.parse_args()
    if args.output and not args.sdk:
        parser.error('Provide --sdk to run the in-memory probes')
    target = HERE/'observed.json.gz'
    previous = json.loads((HERE.parent/'serve-input-item-recovery-20261220/helpers.json').read_bytes())
    hashes = dict(previous=previous['current'], current=identities(SOURCE))
    assert hashes == json.loads((HERE/'helpers.json').read_bytes())
    if args.sdk:
        data = collect(json.loads(args.sdk.read_bytes()))
        if args.output:
            with args.output.open('xb') as out:
                out.write(gzip.compress(json.dumps(data, separators=(',', ':')).encode(), mtime=0))
        verify(data)
        if not args.output:
            assert data == json.load(gzip.open(target))
    else:
        verify(json.load(gzip.open(target)))

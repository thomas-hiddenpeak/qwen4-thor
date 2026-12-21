"""Thor host SDK handoff after a verified release reply and a late stream error."""
import asyncio
import gzip
import importlib.util
import json
from pathlib import Path
import subprocess
import sys

BASE = Path.cwd() / 'docs/evidence/serve-project-restore-ledger-20261222'
spec = importlib.util.spec_from_file_location('ledger', BASE / 'matrix.py')
ledger = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ledger)
CHANGES = dict(user='other-user', safety_identifier='other-safety',
               service_tier='priority', top_p=0.7, truncation='auto',
               prompt_cache_key='other-key', prompt_cache_retention='24h',
               prompt_cache_options={'mode': 'implicit', 'ttl': '12h'})
original = ledger.fixture


def fixture(beta, structured, fault):
    if fault in ('failed', 'incomplete'):
        return original(beta, structured, fault)
    f = original(beta, structured, 'same')
    if fault == 'equivalent':
        f['answer'].update(top_p=1.0, prompt_cache_retention='in-memory')
    elif fault != 'same':
        f['answer'][fault] = CHANGES[fault]
    return f


def collect(plan, output):
    paths = json.loads(plan.read_bytes())

    def run(index):
        py = 'python-' + ledger.PYTHON[index]
        node = 'node-' + ledger.NODE[index % 2]
        proc = subprocess.run([paths[py], '-IB', __file__, '--run', str(index), paths[node]],
                              stdout=subprocess.PIPE, check=True, timeout=180)
        return py, json.loads(proc.stdout)

    # inotify observes all openers of a given record, including other SDKs.
    runs = dict(map(run, range(len(ledger.PYTHON))))
    output.write_bytes(gzip.compress(json.dumps(runs, sort_keys=True).encode(), mtime=0))


if __name__ == '__main__':
    if not __debug__:
        raise SystemExit('Enable Python assertions')
    if sys.argv[1] == '--run':
        ledger.CASES = (*CHANGES, 'same', 'equivalent', 'failed', 'incomplete')
        ledger.fixture = fixture
        asyncio.run(ledger.exercise(int(sys.argv[2]), sys.argv[3]))
    else:
        collect(*map(Path, sys.argv[1:]))

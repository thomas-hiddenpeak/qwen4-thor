"""Reuse the frozen post-tool JSON and SSE cases with the current SDK readers."""
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import gzip
import json
from pathlib import Path
from runpy import run_path
import subprocess
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
contract = run_path(str(HERE.parent / 'serve-structured-refusal-20261221/verify.py'))
RUN = contract['RUN']


def collect(sdk, rows):
    data = json.dumps(rows).encode()

    def run(tag):
        cmd = ([sdk[tag], '-IB', RUN/'read.py', ROOT] if tag.startswith('python-') else
               ['node', RUN/'read.mjs', ROOT, sdk[tag]])
        values = json.loads(subprocess.check_output(cmd, input=data, timeout=90))
        assert values.pop('tag') == tag
        return tag, values

    with ThreadPoolExecutor(3) as pool:
        return dict(pool.map(run, contract['TAGS']))


def verify(runs, rows):
    assert len(rows) == 150 and sum(r['beta'] for r in rows.values()) == 75
    assert set(runs) == set(contract['TAGS'])
    totals = Counter()
    for tag, modes in runs.items():
        assert set(modes) == ({'node'} if tag.startswith('node-') else {'sync', 'asynchronous'})
        for observed in modes.values():
            assert observed.keys() == rows.keys()
            for name, row in rows.items():
                assert observed[name] == contract['expected']('new', name, row), (tag, name, observed[name])
                totals[observed[name][1]] += 1
    assert totals == dict(answer=360, completed=720, rejected=180, failed=120, incomplete=120)
    print('1500 post-tool SDK reads:', totals)


if __name__ == '__main__':
    if not __debug__:
        raise SystemExit('Enable Python assertions')
    rows = contract['fixtures']()
    runs = collect(json.loads(Path(sys.argv[1]).read_bytes()), rows)
    Path(sys.argv[2]).write_bytes(gzip.compress(json.dumps(runs, sort_keys=True).encode(), mtime=0))
    verify(runs, rows)

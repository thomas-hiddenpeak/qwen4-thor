"""Re-submit public pages and references with the pinned SDKs using mock transports."""
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import subprocess
import sys

root = Path(__file__).resolve().parents[2]
suite = root / 'docs/evidence/serve-history-attachments-20261220'
versions = json.loads(Path(sys.argv[1]).read_bytes())
history = json.loads(Path(sys.argv[2]).read_bytes())


def one(tag):
    family, version = tag.split('-')
    cmd = ([versions[tag], '-IB', suite / 'read.py'] if family == 'python' else
           ['node', suite / 'read.mjs', versions[tag], version])
    record = {}
    for name, sample in history.items():
        record[name] = {}
        for mode in ('visible', 'masked'):
            value = json.loads(subprocess.check_output([*cmd, mode], cwd=root, timeout=40,
                               input=json.dumps(sample['pages']).encode()))
            assert value['version'] == version and value['items'] == sample['items']
            rows = sample['items'] if mode == 'visible' else sample['refs']
            assert value['writes'] == [dict(model='cpu', input=rows)]
            record[name][mode] = value
    return tag, record


with ThreadPoolExecutor(6) as pool:
    print(json.dumps(dict(pool.map(one, versions))))

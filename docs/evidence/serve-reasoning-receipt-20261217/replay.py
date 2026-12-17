"""Read only local archives with the six pinned SDK installations and mock HTTP."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import hashlib
import json
import subprocess
import sys

d = Path(__file__).resolve().parent
sys.path.insert(0, str(d))
from matrix import matrix, handoffs, generation_options


if __name__ == '__main__':
    configuration, directory, output = map(Path, sys.argv[1:4])
    config = json.loads(configuration.read_bytes())
    assert sys.argv[4:] in ([], ['--handoffs'], ['--generation'])
    if sys.argv[4:] == ['--handoffs']:
        rows = handoffs()
    elif sys.argv[4:]:
        rows = generation_options()
    else:
        rows = {**matrix(), **handoffs(), **generation_options()}
    payload = json.dumps(rows).encode()

    def run(label):
        lang, version = label.split('-')
        location = config['sdks'][label]
        cmd = ([location, '-IB', d / 'read.py', directory] if lang == 'python' else
               [config['node'], d / 'read.mjs', directory, location, version])
        out = json.loads(subprocess.check_output(cmd, input=payload, timeout=60))
        assert out['sdk'] == label
        return label, out['result']

    with ThreadPoolExecutor(max_workers=4) as pool:
        results = dict(pool.map(run, config['sdks']))
    hashes = {p.name: hashlib.sha256(p.read_bytes()).hexdigest()
              for p in (directory / ('stream_client.' + ext) for ext in ('py', 'mjs', 'd.mts'))}
    with output.open('x') as f:
        json.dump(dict(readers=hashes, results=results), f, separators=(',', ':'))
        f.write('\n')
    for key, result in results.items():
        bad = [k for k, v in rows.items() if result[k] != [v['valid'], v['checkpoint']]]
        print(key, len(rows), len(bad), bad[:2])

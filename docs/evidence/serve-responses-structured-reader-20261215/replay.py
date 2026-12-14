"""Use only local SDK mock transports. No network or service needed."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import hashlib
import json
import subprocess
import sys
d = Path(__file__).resolve().parent
sys.path.insert(0, str(d))
from matrix import matrix

if __name__ == '__main__':
    plan, before, registered, current, sdk6, sdk7 = map(Path, sys.argv[1:])
    paths = json.loads(plan.read_bytes())['sdks']
    paths.update({'node-6.34.0': str(sdk6), 'node-7.47.0': str(sdk7)})
    payload = json.dumps(matrix()).encode()
    def run(args):
        label, src = args
        lang, version = label.split('-')
        location = paths[label]
        cmd = ([location, '-IB', d / 'read.py', src] if lang == 'python' else
               ['node', d / 'read.mjs', src, location, version])
        out = json.loads(subprocess.check_output(cmd, input=payload, timeout=60))
        assert out['sdk'] == label
        return label, out['result']
    with ThreadPoolExecutor(max_workers=4) as pool:
        for name, directory in [('before', before), ('registered', registered), ('current', current)]:
            results = dict(pool.map(run, [(key, directory) for key in paths]))
            hashes = {p.name: hashlib.sha256(p.read_bytes()).hexdigest()
                      for p in (directory / ('stream_client.' + ext) for ext in ['py', 'mjs', 'd.mts'])}
            (d / (name + '.json')).write_text(json.dumps(dict(readers=hashes, results=results),
                                                         separators=(',', ':')) + '\n')
            print(name, {k: sum(row[0] for row in v.values()) for k, v in results.items()}, flush=True)

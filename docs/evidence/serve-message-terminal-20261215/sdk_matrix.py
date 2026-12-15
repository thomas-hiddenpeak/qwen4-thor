"""Check completed and incomplete Responses on the selected installed SDKs."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import json
import subprocess
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2] if HERE.parent.name == 'evidence' else HERE.parents[1]
sys.path.insert(0, str(HERE))
from scenarios import clients, probabilities

def run(work, plan, variant):
    readers = ROOT / 'tools/serve_responses'
    if variant.startswith("archive"):
        readers = work / 'client/tools/serve_responses'
    payload = json.dumps(probabilities() if variant.endswith("-scores") else clients()).encode()
    def call(pair):
        name, sdk = pair
        module = lambda ext: work/('old.'+ext) if variant.startswith('old') else readers/('stream_client.'+ext)
        cmd = ([sdk, '-IBWignore', work/'python.py', module('py')] if name.startswith('python-')
               else [plan['node'], work/'node.mjs', sdk, module('mjs')])
        output = subprocess.run(cmd, input=payload, capture_output=True, timeout=45)
        if output.returncode:
            (work/(name+'-'+variant+'.err')).write_bytes(output.stderr)
            raise ValueError(name)
        obj = json.loads(output.stdout)
        assert name.endswith('-'+obj['version'])
        return name, obj['cases']
    with ThreadPoolExecutor(3) as pool:
        result = dict(pool.map(call, sorted(plan['sdks'].items())))
    (work/(variant+'.json')).write_text(json.dumps(result, ensure_ascii=False)+'\n')
    for key, data in result.items():
        print(key, sum(r[0]=='completed' for v in data.values() for r in v.values()))


if __name__ == '__main__':
    run(HERE, json.loads(Path(sys.argv[1]).read_bytes()), sys.argv[2])

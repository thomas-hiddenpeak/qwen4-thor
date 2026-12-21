"""Exercise the original mixed write, replay and resume paths on the two unpacked clients."""
from concurrent.futures import ThreadPoolExecutor
import gzip
from hashlib import sha256
import json
from pathlib import Path
import runpy
import subprocess
import sys

HERE = Path(__file__).resolve().parent
V = runpy.run_path(str(HERE/'cases.py'))
SOURCE = V['SOURCE']
ROOT = V['ROOT']
PRIOR = ROOT/'docs/evidence/serve-response-result-owners-20261221'
sys.path.insert(0,str(SOURCE))
BASE = runpy.run_path(str(SOURCE/'verify.py'))


def collect(sdk,work,label):
    phase = 'old' if label == 'old' else 'new'
    root = PRIOR if phase=='old' else HERE
    proof = json.loads((root/'readback.json').read_bytes())
    assert sha256((work/(phase+'.tar.gz')).read_bytes()).hexdigest()==proof['final_archive_sha256']
    for name, digest in proof['files'].items():
        assert sha256((work/phase/name).read_bytes()).hexdigest()==digest
    data = V['MIXED']['cases']() if label=='regression' else V['cases']()
    payload = json.dumps(data).encode()

    def execute(tag):
        cmd = ([sdk[tag],'-IB',SOURCE/'client.py',work/phase] if tag.startswith('python-')
               else ['node',SOURCE/'client.mjs',work/phase,sdk[tag]])
        return json.loads(subprocess.check_output(cmd,input=payload,timeout=180))

    tags = BASE['VERSIONS']
    with ThreadPoolExecutor(3) as pool:
        return dict(zip(tags,pool.map(execute,tags),strict=True))


if __name__ == '__main__':
    sdk, work, label, output = sys.argv[1:]
    assert label in ('old','new','regression')
    result = collect(json.loads(Path(sdk).read_bytes()),Path(work),label)
    with Path(output).open('xb') as file:
        file.write(gzip.compress(json.dumps(result,separators=(',',':')).encode(),mtime=0))

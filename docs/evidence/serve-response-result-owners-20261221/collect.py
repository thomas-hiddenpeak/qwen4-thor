"""Compare the two unpacked eight-file clients without network access."""
from concurrent.futures import ThreadPoolExecutor
import gzip
from hashlib import sha256
import json
from pathlib import Path
import runpy
import subprocess
import sys

HERE = Path(__file__).resolve().parent
PRIOR = HERE.parent/'serve-function-media-continuation-20261221'
V = runpy.run_path(str(HERE/'cases.py'))
TAGS = V['BASE']['BASE']['TAGS']


def collect(sdk,work):
    for phase, root in [('old',PRIOR),('new',HERE)]:
        proof = json.loads((root/'readback.json').read_bytes())
        assert sha256((work/(phase+'.tar.gz')).read_bytes()).hexdigest()==proof['final_archive_sha256']
        for name, digest in proof['files'].items():
            assert sha256((work/phase/name).read_bytes()).hexdigest()==digest
    rows = V['cases']()
    scripts = dict(read=(V['SOURCE'],'read',rows),build=(V['BUILDER'],'client',V['builders'](rows)),
                   regression=(V['BUILDER'],'client',runpy.run_path(str(V['BUILDER']/'cases.py'))['cases']()))

    def execute(stage, tag):
        phase, label = stage.split('/')
        folder, script, vectors = scripts[label]
        cmd = ([sdk[tag],'-IB',folder/(script+'.py'),work/phase] if tag.startswith('python-')
               else ['node',folder/(script+'.mjs'),work/phase,sdk[tag]])
        return json.loads(subprocess.check_output(cmd,input=json.dumps(vectors).encode(),timeout=90))

    with ThreadPoolExecutor(3) as pool:
        stages = ['old/read','new/read','old/build','new/build','new/regression']
        jobs = {(s,t):pool.submit(execute,s,t) for s in stages for t in TAGS}
        return {s:{t:jobs[s,t].result() for t in TAGS} for s in stages}


if __name__ == '__main__':
    sdk, work, output = map(Path,sys.argv[1:])
    result = collect(json.loads(sdk.read_bytes()),work)
    with output.open('xb') as file:
        file.write(gzip.compress(json.dumps(result,separators=(',',':')).encode(),mtime=0))

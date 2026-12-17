"""Usage: run.py sdk-paths.json base|guarded|batch build/output helper_directory [SDK...]"""
import concurrent.futures
import json
from pathlib import Path
import subprocess
import sys

here = Path(__file__).resolve().parent
paths = json.load(open(sys.argv[1]))
variant, output = sys.argv[2], Path(sys.argv[3])
assert variant in ('base','guarded','batch') and Path('build').resolve() in output.resolve().parents
output.mkdir()
def run(sdk):
    path = paths['sdks'][sdk]
    args = ([path,'-IB',here/'python_probe.py',Path(sys.argv[4]).resolve(),variant] if sdk.startswith('python-')
            else [paths['node'],here/'node_probe.mjs',Path(sys.argv[4]).resolve(),variant,path])
    proc = subprocess.run(args,capture_output=True,timeout=70)
    (output/(sdk+'.err')).write_bytes(proc.stderr)
    if proc.returncode:
        print(sdk,proc.returncode,proc.stderr.decode()[-290:])
        return False
    d = json.loads(proc.stdout)
    assert sdk.endswith('-'+d['version'])
    (output/(sdk+'.json')).write_bytes(proc.stdout)
    print(sdk,len(d['async_']),d['async_'][0])
    return True
with concurrent.futures.ThreadPoolExecutor(4) as pool:
    passed=list(pool.map(run, sys.argv[5:] or paths['sdks']))
sys.exit(int(not all(passed)))

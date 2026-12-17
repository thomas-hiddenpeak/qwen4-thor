"""Run SDK resources against the saved receipt responses through mock transports."""
from pathlib import Path
import concurrent.futures
import json
import subprocess
import sys

here = Path(__file__).resolve().parent
root = here.parents[2]
sys.path[:0] = [str(here), str(root)]
from tools.serve_audit import stored_write_matrix as matrix

versions = json.loads(Path(sys.argv[1]).read_bytes())
out = Path(sys.argv[2]).resolve()
assert (root/'build').resolve() in out.parents
out.mkdir(parents=True, mode=0o700)
assert set(versions['sdks']) == set(matrix.sdk_index(matrix.EVIDENCE))
rows = matrix.receipt_cases()


def program(name):
    exe = versions['sdks'][name]
    args = ([exe, '-IB', here/'lookup.py'] if name.startswith('python-') else
            [versions['node'], here/'lookup.mjs', exe])
    run = subprocess.run(args, input=json.dumps(dict(sdk=name,rows=rows)).encode(),
                         capture_output=True, timeout=105)
    if run.returncode:
        (out/(name+'.err')).write_bytes(run.stderr)
        raise RuntimeError(name)
    result = json.loads(run.stdout)
    assert result['version']==name.split('-')[1]
    (out/(name+'.json')).write_bytes(run.stdout)
    print(name, len(rows), len(result['reports']), flush=True)


with concurrent.futures.ThreadPoolExecutor(6) as pool:
    list(pool.map(program, sorted(versions['sdks'])))

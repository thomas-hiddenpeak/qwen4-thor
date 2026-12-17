from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import json, subprocess, sys

here = Path(__file__).resolve().parent
plan = json.loads((here/'paths.json').read_bytes())
out = here/'sdks'
out.mkdir(exist_ok=True)


def check(k):
    p = plan['sdks'][k]
    args = [p, '-IB', here/'sdk.py'] if k.startswith('python') else [
        plan['node'], here/'sdk.mjs', p]
    item = subprocess.run(args, capture_output=True, timeout=55)
    (out/(k+'.err')).write_bytes(item.stderr)
    if item.returncode:
        print(k, item.stderr.decode()[-390:])
        return False
    result = json.loads(item.stdout)
    assert result['version'] == k.split('-')[1]
    (out/(k+'.json')).write_bytes(item.stdout)
    print(k, result['reports'])
    return all(trace == dict(lost=['0', '1'], conflict=['0'])
               for trace in result['reports'].values())


with ThreadPoolExecutor(6) as pool:
    assert all(list(pool.map(check, sys.argv[1:] or plan['sdks'])))

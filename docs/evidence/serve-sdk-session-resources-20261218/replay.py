"""Run SDK resources against the saved reject responses through mock transports."""
from pathlib import Path
import concurrent.futures
import csv
import json
import subprocess
import sys

here = Path(__file__).resolve().parent
root = here.parents[2]
sys.path[:0] = [str(here), str(root)]
from calls import CALLS
from tools.serve_audit import stored_write_matrix as matrix

versions = json.loads(Path(sys.argv[1]).read_bytes())
out = Path(sys.argv[2]).resolve()
assert (root/'build').resolve() in out.parents
out.mkdir(parents=True, mode=0o700)
assert set(versions['sdks']) == set(matrix.sdk_index(matrix.EVIDENCE))
routes = matrix.bound_record(matrix.EVIDENCE, matrix.SESSION_WRITES, 'routes.json')
data = matrix.bound_record(matrix.EVIDENCE, matrix.SESSION_WRITES, 'observation.json.gz')
wire = matrix.bound_record(matrix.EVIDENCE, matrix.SESSION_WRITES, 'wire.json.gz')
probes = data['after']['business']
assert probes['status']=='PASS' and len(routes)==28
requests = {r['name']:r for r in probes['requests']}
with (matrix.EVIDENCE/matrix.METHODS).open(newline='') as source:
    methods = {(r['method'], '/v1'+r['path'], r['sdk']):r['sdk_access']
               for r in csv.DictReader(source)}


def program(name):
    rows = []
    for index, route in enumerate(routes):
        if methods.get((route['method'], route['template'], name)) != 'resource':
            continue
        key = 'guard-'+str(index)
        request = requests[key]
        assert request['status']==409 and request['retry']==['false']
        assert request['method']==route['method'] and request['path']==route['uri']
        response = wire[key+'.wire']
        assert json.loads(response)['error']['code']==matrix.UNKNOWN
        rows.append(dict(index=index, call=CALLS[index], status=request['status'],
                         wire=response, stop=request['retry'][0]))
    exe = versions['sdks'][name]
    args = ([exe, '-IB', here/'sdk.py'] if name.startswith('python-') else
            [versions['node'], here/'sdk.mjs', exe])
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

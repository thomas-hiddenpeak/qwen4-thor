"""Capture the native decision and the companion decision on each identical input."""
from collections import Counter
from hashlib import sha256
import gzip
import json
from pathlib import Path
import subprocess
import sys
import tempfile

here = Path(__file__).resolve().parent
root = here.parents[2]
work = root/'build'/here.name
sys.path[:0] = [str(here), str(root)]
from cases import bodies, identity


def variants(fixture=bodies):
    for key, body in fixture().items():
        for beta in (False, True):
            for count in (False, True):
                yield ('agent' if beta else 'public') + ('/count/' if count else '/create/') + key, dict(
                    body=body, beta=beta, count=count)


def native(fixture=bodies, *, reuse=True):
    from cases import prior, digest, fixtures
    stored = json.load(gzip.open(prior/'unit.json.gz'))
    source = stored['link']
    probe = work.parent/prior.name/'probe'
    assert sha256(probe.read_bytes()).hexdigest() == source['probe_sha256']
    tasks = dict(variants(fixture))
    reused = {}
    for k,r in (stored["after"] if reuse else {}).items():
        key = 'public/'+k
        row = tasks.pop(key)
        assert r['body']==digest(row['body'])
        reused[key]=dict(request=identity(row),**r)
    with tempfile.TemporaryDirectory(dir=work) as tmp:
        proc = subprocess.run([probe, Path(tmp)/'objects'], input=''.join(
            json.dumps(row)+'\n' for row in tasks.values()), text=True, capture_output=True, check=True, timeout=90)
    return reused | {k: dict(request=identity(row), **json.loads(line))
            for (k,row),line in zip(tasks.items(),proc.stdout.splitlines(),strict=True)}


def validate(fixture=bodies, *, explicit=False):
    from tools.serve_protocol.check_contract import load_validators, Validator
    app = json.loads((root/'docs/serve-application-v1.schema.json').read_bytes())
    checks = load_validators()
    routes = {(False,False): checks['responses'], (False,True): checks['input_tokens']}
    for count, kind in [(True, 'input_tokens_request'), (False, 'response_create')]:
        if explicit:
            routes[False,count] = Validator({'$ref':'#/$defs/'+kind, '$defs':app['$defs']})
        routes[True,count] = Validator({'$ref':'#/$defs/agent_history_'+kind, '$defs':app['$defs']})
    report = {}
    for key,row in variants(fixture):
        request = identity(row)
        check = routes[row['beta'], row['count']]
        err = next(check.iter_errors(row['body']), None)
        assert identity(row) == request
        report[key] = dict(request=request, accepted=err is None,
                           path=list(err.absolute_path) if err is not None else [])
    return report


if __name__ == '__main__':
    tag = sys.argv[1]
    results = native() if tag=='native' else validate(explicit=True)
    with (work/(tag+'.json')).open('x') as f:
        json.dump(results, f)
    oracle = json.loads((work/'native.json').read_bytes())
    print(Counter((r['accepted'],results[k]['accepted']) for k,r in oracle.items()))
    for k,r in oracle.items():
        if k.startswith('public/create/') and r['accepted'] != results[k]['accepted']:
            print(k.split('/')[-1], r['status'], r['param'], r['message'][:70], results[k]['path'])
